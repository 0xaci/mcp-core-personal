# MCP-CORE Personal — Power-Boost CLI EXE derleme betigi
#
# Kullanim (bu klasorden):
#   powershell -ExecutionPolicy Bypass -File build_boost.ps1
#
# Cikti: dist\MCP-Power-Boost.exe  (tek dosya, konsol acilir)
#   - Kurulu MCP'lere Power-Boost ekler/kaldirir/denetler.
#   - Cift tiklayinca interaktif menu acar.
#   - Komut satirindan: MCP-Power-Boost.exe install filesystem-power

param(
    [switch]$RequireSigning,
    [switch]$AllowUnsignedSmokeFallback,
    [string]$SigningThumbprint = $env:MCPCORE_SIGNING_THUMBPRINT,
    [string]$SigningTimestampUrl = "http://timestamp.digicert.com"
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $RepoRoot
. "$PSScriptRoot\signing.ps1"
if ($RequireSigning -and $AllowUnsignedSmokeFallback) {
    Write-Error "Imzali Power-Boost build'inde unsigned smoke fallback kullanilamaz."
}
$null = Assert-McpSigningReady -Thumbprint $SigningThumbprint `
    -Required:$RequireSigning

function Get-AppVersion {
    $match = Select-String -Path "mcpcore\appmeta.py" `
        -Pattern 'APP_VERSION\s*(?::[^=]+)?=\s*"([^"]+)"'
    if (-not $match) { Write-Error "mcpcore\appmeta.py icinde surum bulunamadi." }
    return $match.Matches[0].Groups[1].Value
}

# Python yorumlayicisini bul (diger build scriptleriyle tutarli: python -> py).
$pyCmd = Get-Command python -ErrorAction SilentlyContinue
if (-not $pyCmd) { $pyCmd = Get-Command py -ErrorAction SilentlyContinue }
if (-not $pyCmd) { Write-Error "Python bulunamadi (PATH'te 'python' ya da 'py' yok)." }
$python = $pyCmd.Source

Write-Host "[1/4] PyInstaller kuruluyor/guncelleniyor..."
& $python -m pip install --upgrade pyinstaller --quiet --disable-pip-version-check

Write-Host "[2/4] Surum kaynagi ve EXE metadata'si hazirlaniyor..."
$version = Get-AppVersion
$parts = @($version.Split('.') | ForEach-Object { [int]$_ })
while ($parts.Count -lt 4) { $parts += 0 }
$versionTuple = "($($parts[0]), $($parts[1]), $($parts[2]), $($parts[3]))"
$versionDir = Join-Path $RepoRoot "build\power-boost"
New-Item -ItemType Directory -Path $versionDir -Force | Out-Null
$versionFile = Join-Path $versionDir "version-info.txt"
$versionInfo = @"
VSVersionInfo(
  ffi=FixedFileInfo(filevers=$versionTuple, prodvers=$versionTuple,
    mask=0x3f, flags=0x0, OS=0x40004, fileType=0x1, subtype=0x0, date=(0, 0)),
  kids=[StringFileInfo([StringTable('040904B0', [
    StringStruct('CompanyName', 'MCP-CORE'),
    StringStruct('FileDescription', 'MCP-CORE Personal Power-Boost'),
    StringStruct('FileVersion', '$version'),
    StringStruct('InternalName', 'MCP-Power-Boost'),
    StringStruct('OriginalFilename', 'MCP-Power-Boost.exe'),
    StringStruct('ProductName', 'MCP-CORE Personal Power-Boost'),
    StringStruct('ProductVersion', '$version')
  ])]), VarFileInfo([VarStruct('Translation', [1033, 1200])])]
)
"@
[System.IO.File]::WriteAllText(
    $versionFile, $versionInfo, (New-Object System.Text.UTF8Encoding $false))

Write-Host "[3/4] EXE derleniyor..."
if (-not (Test-Path "assets\icon.ico")) {
    Write-Host "  ikon uretiliyor..."
    & $python tools\make_icon.py
}
$buildStart = Get-Date
# mcp_extender mcpcore'u IMPORT etmez; yalniz curated.json'i DOSYA olarak okur
# (_catalog_path once sys._MEIPASS altina bakar). Bu yuzden modulleri toplamak
# yerine yalniz katalog verisini gom: 'audit' EXE'de de calisir, EXE sismez.
$catalog = "mcpcore\catalog\curated.json"
if (-not (Test-Path $catalog)) {
    Write-Error "Katalog bulunamadi: $catalog (proje kokunden calistirin)."
}
& $python -m PyInstaller --noconfirm --clean --onefile `
    --name "MCP-Power-Boost" `
    --icon "assets\icon.ico" `
    --version-file $versionFile `
    --add-data "$catalog;mcpcore\catalog" `
    tools\mcp_extender.py

if ($LASTEXITCODE -ne 0) {
    Write-Error "PyInstaller hata kodu $LASTEXITCODE ile bitti; exe GUNCELLENMEDI."
}
if (-not (Test-Path "dist\MCP-Power-Boost.exe")) {
    Write-Error "Derleme basarisiz: dist\MCP-Power-Boost.exe olusmadi"
}
if ((Get-Item "dist\MCP-Power-Boost.exe").LastWriteTime -lt $buildStart) {
    Write-Error ("dist\MCP-Power-Boost.exe YENILENMEDI (dosya kilitli " +
                 "olabilir). Calisan kopyalari kapatip tekrar deneyin.")
}
Invoke-McpCodeSign -Path "dist\MCP-Power-Boost.exe" `
    -Thumbprint $SigningThumbprint -TimestampUrl $SigningTimestampUrl `
    -Required:$RequireSigning | Out-Null

Write-Host "[4/4] Katalog ve surum smoke testi..."
$smokeExit = $null
$smokeError = ""
try {
    $smoke = Start-Process -FilePath (
        Join-Path $RepoRoot "dist\MCP-Power-Boost.exe"
    ) -ArgumentList @("audit") -NoNewWindow -Wait -PassThru
    $smokeExit = $smoke.ExitCode
}
catch {
    # WDAC/AppLocker yeni imzasiz PyInstaller child EXE'sini process
    # olusmadan engelleyebilir. Imzali release'te bu her zaman fatal; kullanici
    # acikca unsigned paket istediyse ayni kaynakla katalog smoke'u kosulur.
    $smokeError = $_.Exception.Message
}
if ($smokeExit -ne 0) {
    if ($AllowUnsignedSmokeFallback -and -not $RequireSigning) {
        Write-Warning ("Power-Boost unsigned EXE smoke testi Windows ilkesi " +
                       "tarafindan engellendi veya basarisiz oldu (kod " +
                       "$smokeExit; $smokeError); kaynak katalog denetimi " +
                       "fallback'i kosuluyor.")
        & $python "tools\mcp_extender.py" audit
        if ($LASTEXITCODE -ne 0) {
            Write-Error "Power-Boost kaynak katalog denetimi basarisiz."
        }
    }
    else {
        Write-Error "Power-Boost EXE smoke testi basarisiz (kod $smokeExit)."
    }
}
$productVersion = (Get-Item "dist\MCP-Power-Boost.exe").VersionInfo.ProductVersion
if ($productVersion -ne $version) {
    Write-Error "Power-Boost surumu uyusmuyor: EXE='$productVersion', beklenen='$version'."
}

Write-Host "Tamam."
$size = [Math]::Round((Get-Item "dist\MCP-Power-Boost.exe").Length / 1MB, 1)
Write-Host ""
Write-Host "  Cikti : dist\MCP-Power-Boost.exe  ($size MB)"
Write-Host "  Surum : $version"
Write-Host "  Test  : dist\MCP-Power-Boost.exe list"
Write-Host ""
