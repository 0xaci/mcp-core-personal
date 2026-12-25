# MCP-CORE Personal — dagitilabilir Setup EXE derleme betigi
#
# Kullanim (proje kokunden ya da bu klasorden):
#   powershell -ExecutionPolicy Bypass -File scripts\build_installer.ps1
#
# Sira:
#   1. Ikon + sihirbaz gorselleri (stdlib) + LICENSE senkronu (LICENSE.txt -> EN)
#   2. build_exe.ps1 (PyInstaller ile tek-dosya EXE; kendi smoke testini yapar)
#   3. Power-Boost yoneticisini ayni surumle derle ve dogrula
#   4. Surumu mcpcore\appmeta.py'den oku; EXE ve pyproject ile tutarliligi dogrula
#   5. Inno Setup (ISCC) ile Setup.exe derle
#   6. SHA-256 checksum yan dosyasi
#
# Cikti:  dist\MCP-CORE-Personal-Setup-<surum>.exe  (kurulum + kalintisiz kaldirici)
#
# Onkosul: Inno Setup 6.3+ (yalniz BUILD makinesinde; calisma-zamani bagimliligi
# DEGIL — PyInstaller gibi bir derleme aracidir).
#
# Parametreler (build_exe.ps1'e gecirilir):
#   -SkipTests       Derleme oncesi pytest suite'ini atla (hizli yerel deneme).
#   -EnableObfuscation PyArmor'i acikca etkinlestir (varsayilan kapali).
#   -NoObfuscation     Eski komutlarla geriye uyumlu alias.
#   -AllowUnsigned     Yalniz yerel test icin imzasiz paketlemeye izin verir.
# Varsayilan release akisi backend, shell ve setup icin Authenticode zorunlu tutar.

param(
    [switch]$SkipTests,
    [switch]$NoObfuscation,
    [switch]$EnableObfuscation,
    [switch]$AllowUnsigned,
    [string]$SigningThumbprint = $env:MCPCORE_SIGNING_THUMBPRINT,
    [string]$SigningTimestampUrl = "http://timestamp.digicert.com"
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $RepoRoot
. "$PSScriptRoot\signing.ps1"
$RequireSigning = -not $AllowUnsigned
$null = Assert-McpSigningReady -Thumbprint $SigningThumbprint `
    -Required:$RequireSigning

function Get-AppVersion {
    # Tek surum kaynagi: mcpcore\appmeta.py:APP_VERSION. Regex tip annotation'ini
    # (or. `APP_VERSION: Final[str] = "1.8.1"`) de tolere eder.
    param([string]$AppmetaPath)
    if (-not (Test-Path $AppmetaPath)) { Write-Error "appmeta bulunamadi: $AppmetaPath" }
    $m = Select-String -Path $AppmetaPath -Pattern 'APP_VERSION\s*(?::[^=]+)?=\s*"([^"]+)"'
    if (-not $m) { Write-Error "Surum bulunamadi: $AppmetaPath icinde APP_VERSION yok." }
    return $m.Matches[0].Groups[1].Value
}

function Find-Python {
    foreach ($name in @("python", "py")) {
        $cmd = Get-Command $name -ErrorAction SilentlyContinue
        if ($cmd -and $cmd.Source -and (Test-Path $cmd.Source)) { return $cmd.Source }
    }
    Write-Error "Python bulunamadi (PATH'te 'python' ya da 'py' yok)."
}

function Find-Iscc {
    $cmd = Get-Command ISCC.exe -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    foreach ($c in @(
            "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe",
            "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
            "$env:ProgramFiles\Inno Setup 6\ISCC.exe")) {
        if (Test-Path $c) { return $c }
    }
    Write-Error ("Inno Setup 6 bulunamadi (ISCC.exe). Kurmak icin: " +
                 "https://jrsoftware.org/isdl.php  (Inno Setup 6.3+).")
}

# Pahali asset/PyInstaller adimlarindan once tum release araclarini dogrula.
$iscc = Find-Iscc

# ------------------------------------------------------------
# [1/6] Gorseller + LICENSE senkronu (stdlib)
# ------------------------------------------------------------
Write-Host "[1/6] Ikon ve sihirbaz gorselleri uretiliyor (stdlib)..."
$python = Find-Python
& $python "tools\make_icon.py"
if ($LASTEXITCODE -ne 0) { Write-Error "make_icon.py hata kodu $LASTEXITCODE." }
& $python "tools\make_wizard_images.py"
if ($LASTEXITCODE -ne 0) { Write-Error "make_wizard_images.py hata kodu $LASTEXITCODE." }
foreach ($asset in @("assets\icon.ico", "installer\wizard.bmp", "installer\wizard-small.bmp")) {
    if (-not (Test-Path $asset)) { Write-Error "Gorsel uretilemedi: $asset" }
}

# LICENSE-en.txt'i kok LICENSE.txt'ten BOM'lu kopyalayarak tek kaynaktan senkron tut.
# Setup, kurulum oncesi SECILEN DILDE (TR + EN) LICENSE gosterip kabul ister.
$enInst = Join-Path $RepoRoot "installer\LICENSE-en.txt"
$licPath = Join-Path $RepoRoot "LICENSE.txt"
if (Test-Path $licPath) {
    # .NET ile oku/yaz: ReadAllText BOM'u soyar, WriteAllText tek BOM ekler
    # (Get-Content -Encoding UTF8'in cift-BOM/ANSI tuhafliklarini onler).
    $lic = [System.IO.File]::ReadAllText($licPath)
    [System.IO.File]::WriteAllText($enInst, $lic, (New-Object System.Text.UTF8Encoding $true))
}
foreach ($lic in @("installer\LICENSE-tr.txt", "installer\LICENSE-en.txt", "LICENSE.txt")) {
    if (-not (Test-Path $lic)) { Write-Error "Lisans dosyasi yok: $lic" }
}

# ------------------------------------------------------------
# [2/6] EXE derle (build_exe.ps1 kendi testini/smoke'unu yapar)
# ------------------------------------------------------------
Write-Host "[2/6] EXE derleniyor (build_exe.ps1)..."
$exeArgs = @{}
if ($SkipTests) { $exeArgs["SkipTests"] = $true }
if ($NoObfuscation) { $exeArgs["NoObfuscation"] = $true }
if ($EnableObfuscation) { $exeArgs["EnableObfuscation"] = $true }
$exeArgs["SigningThumbprint"] = $SigningThumbprint
$exeArgs["SigningTimestampUrl"] = $SigningTimestampUrl
if ($RequireSigning) { $exeArgs["RequireSigning"] = $true }
if ($AllowUnsigned) { $exeArgs["AllowUnsignedSmokeFallback"] = $true }
& "$PSScriptRoot\build_exe.ps1" @exeArgs
if ($LASTEXITCODE -ne 0) { Write-Error "EXE derlemesi basarisiz; setup uretilmedi." }
Set-Location $RepoRoot
# TEK-exe mimarisi: launcher + gomulu backend = dist\MCP-CORE-Personal.exe.
# build_exe.ps1 surum smoke'unu (backend --version-file) kendi yapar.
$shellPath = Join-Path $RepoRoot "dist\MCP-CORE-Personal.exe"
if (-not (Test-Path $shellPath)) { Write-Error "dist\MCP-CORE-Personal.exe yok; build_exe.ps1 calismadi." }

# ------------------------------------------------------------
# [3/6] Power-Boost EXE derle ve dogrula
# ------------------------------------------------------------
Write-Host "[3/6] Power-Boost EXE derleniyor..."
$boostArgs = @{
    SigningThumbprint = $SigningThumbprint
    SigningTimestampUrl = $SigningTimestampUrl
}
if ($RequireSigning) { $boostArgs["RequireSigning"] = $true }
if ($AllowUnsigned) { $boostArgs["AllowUnsignedSmokeFallback"] = $true }
& "$PSScriptRoot\build_boost.ps1" @boostArgs
if ($LASTEXITCODE -ne 0) { Write-Error "Power-Boost EXE derlemesi basarisiz." }
Set-Location $RepoRoot
$boostPath = Join-Path $RepoRoot "dist\MCP-Power-Boost.exe"
if (-not (Test-Path $boostPath)) {
    Write-Error "dist\MCP-Power-Boost.exe yok; setup Power-Boost olmadan uretilmedi."
}

# ------------------------------------------------------------
# [4/6] Surum: appmeta -> EXE -> pyproject tutarliligi
# ------------------------------------------------------------
Write-Host "[4/6] Surum okunuyor ve tutarlilik dogrulaniyor..."
$version = Get-AppVersion -AppmetaPath (Join-Path $RepoRoot "mcpcore\appmeta.py")
Write-Host "  Surum: $version"

# Backend surum smoke'u build_exe.ps1 icinde (--version-file) yapildi; burada
# yalniz tek exe'nin uretildigini ve appmeta<->pyproject tutarliligini dogrularuz.

# pyproject.toml surumu appmeta ile sapmissa EXE farkli surum gosterebilir; erken uyar.
$pyprojectPath = Join-Path $RepoRoot "pyproject.toml"
$pyVerMatch = Select-String -Path $pyprojectPath -Pattern '^version\s*=\s*"([^"]+)"'
if ($pyVerMatch -and $pyVerMatch.Matches[0].Groups[1].Value -ne $version) {
    Write-Error ("Surum uyusmuyor: pyproject.toml='$($pyVerMatch.Matches[0].Groups[1].Value)' " +
                 "ama mcpcore\appmeta.py='$version'. Ikisini de guncelleyip tekrar deneyin.")
}

# ------------------------------------------------------------
# [5/6] Inno Setup derleyici
# ------------------------------------------------------------
Write-Host "[5/6] Inno Setup derleyici (ISCC.exe) araniyor..."
Write-Host "  ISCC: $iscc"

# ------------------------------------------------------------
# [6/6] Setup derle + checksum
# ------------------------------------------------------------
Write-Host "[6/6] Setup derleniyor..."
$setupStart = Get-Date
& $iscc "installer\MCP-CORE-Personal.iss" "/DAppVersion=$version"
if ($LASTEXITCODE -ne 0) { Write-Error "Inno Setup derleme hatasi (kod $LASTEXITCODE)." }

$out = "dist\MCP-CORE-Personal-Setup-$version.exe"
if (-not (Test-Path $out)) { Write-Error "Beklenen cikti olusmadi: $out" }
if ((Get-Item $out).LastWriteTime -lt $setupStart) {
    Write-Error "$out YENILENMEDI. Eski setup dosyasi kaliyor olabilir."
}
Invoke-McpCodeSign -Path $out -Thumbprint $SigningThumbprint `
    -TimestampUrl $SigningTimestampUrl -Required:$RequireSigning | Out-Null
$size = [Math]::Round((Get-Item $out).Length / 1MB, 1)
$sha = (Get-FileHash -Path $out -Algorithm SHA256).Hash
# Checksum'i yan dosyaya yaz (dagitim butunlugu icin).
"$sha  MCP-CORE-Personal-Setup-$version.exe" |
    Out-File -FilePath "$out.sha256" -Encoding ascii

Write-Host ""
Write-Host "  Tamam."
Write-Host "  Cikti  : $out  ($size MB)"
Write-Host "  SHA256 : $sha"
Write-Host "  Checksum dosyasi: $out.sha256"
Write-Host "  Test   : $out  (sihirbazi calistirir)"
Write-Host ""
