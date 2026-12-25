# MCP Core Personal — .NET WebView2 native shell derleme betigi
#
# Kullanim:
#   powershell -ExecutionPolicy Bypass -File scripts\build_shell.ps1
#   powershell -ExecutionPolicy Bypass -File scripts\build_shell.ps1 -Publish
#
# Cikti:
#   desktop-shell\bin\Release\net8.0-windows\   (build)
#   dist\shell\                                  (-Publish ile yayinlanan exe)
#
# Onkosul (yalniz BUILD makinesinde):
#   - .NET 8 SDK (dotnet CLI)
#   - Calisma zamani: WebView2 Evergreen Runtime (installer kurar)
#
# Akis:
#   1. Icon asset'lerini uret/dogrula (desktop-shell\AppIcon.ico dahil).
#   2. dotnet restore + build (Release).
#   3. -Publish ise framework-dependent tek klasor yayini (dist\shell).

param(
    [switch]$Publish,
    [string]$Configuration = "Release"
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$proj = Join-Path $root "desktop-shell\McpCorePersonal.Desktop.csproj"
$appmeta = Join-Path $root "mcpcore\appmeta.py"
$versionMatch = Select-String -Path $appmeta `
    -Pattern 'APP_VERSION\s*(?::[^=]+)?=\s*"([^"]+)"'
if (-not $versionMatch) { throw "APP_VERSION okunamadi: $appmeta" }
$version = $versionMatch.Matches[0].Groups[1].Value
$versionArgs = @("-p:Version=$version", "-p:FileVersion=$version.0")

Write-Host "==> Icon asset'leri dogrulaniyor (AppIcon.ico dahil)..." -ForegroundColor Cyan
python (Join-Path $root "scripts\generate_icons.py")
if ($LASTEXITCODE -ne 0) { throw "Icon asset uretimi/dogrulamasi basarisiz." }

# dotnet var mi?
$dotnet = (Get-Command dotnet -ErrorAction SilentlyContinue)
if ($null -eq $dotnet) {
    throw ".NET SDK (dotnet) bulunamadi. .NET 8 SDK kurun: https://dotnet.microsoft.com/download"
}

Write-Host "==> dotnet restore..." -ForegroundColor Cyan
dotnet restore $proj
if ($LASTEXITCODE -ne 0) { throw "dotnet restore basarisiz." }

Write-Host "==> dotnet build ($Configuration)..." -ForegroundColor Cyan
dotnet build $proj -c $Configuration --no-restore @versionArgs
if ($LASTEXITCODE -ne 0) { throw "dotnet build basarisiz." }

if ($Publish) {
    $outDir = Join-Path $root "dist\shell"
    Write-Host "==> dotnet publish -> $outDir" -ForegroundColor Cyan
    dotnet publish $proj -c $Configuration -r win-x64 --self-contained false `
        -p:PublishSingleFile=false @versionArgs -o $outDir
    if ($LASTEXITCODE -ne 0) { throw "dotnet publish basarisiz." }
    Write-Host "==> Yayin tamam: $outDir" -ForegroundColor Green
} else {
    Write-Host "==> Build tamam." -ForegroundColor Green
}
