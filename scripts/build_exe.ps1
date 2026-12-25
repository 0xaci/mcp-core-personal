# MCP-CORE Personal — Windows uygulama derleme betigi (EXE)
#
# Kullanim:
#   powershell -ExecutionPolicy Bypass -File scripts\build_exe.ps1
#
# Cikti: TEK exe ->  dist\MCP-CORE-Personal.exe
#   (.NET WebView2 launcher + GOMULU Python backend, self-contained.
#    Backend calismada LocalAppData'ya cikar; .NET runtime gerekmez.)
#
# Setup uretmek icin: scripts\build_installer.ps1 (bu tek exe'yi paketler).
#
# Akis:
#   1. PyInstaller + PyArmor ile backend exe (mcp-core-backend.exe)
#   2. Uygun .py dosyalari PyArmor ile obfuscate edilir (free limit -> skip)
#   3. backend exe .NET launcher'a gomulur ve dotnet publish ile TEK self-contained
#      exe uretilir (MCP-CORE-Personal.exe)
#
# Onkosul: Python + PyInstaller/PyArmor; .NET 8+ SDK (dotnet).
#
# Not:
#   PyArmor free/trial buyuk scriptlerde "out of license" hatasi verebilir.
#   Bu script o durumda dosyayi korumasiz birakir ve derlemeye devam eder.
#   kernel.py su an korumasiz birakilir. Onu da korumak icin kucuk modullere bolmek gerekir.
#
# Parametre:
#   -SkipTests   Derleme oncesi pytest suite'ini atlar (hizli yerel deneme icin).
#                Varsayilan: testler calisir, basarisizsa derleme baslamaz.
#   -EnableObfuscation
#                PyArmor adimini acikca etkinlestirir. Varsayilan kapali kalir:
#                WDAC/Application Control imzasiz PyArmor runtime DLL'ini
#                engelleyebilir; uyumlu ve tekrarlanabilir release onceliklidir.
#   -NoObfuscation Eski komutlarla geriye uyumlu alias (artik varsayilan).
#   -SigningThumbprint CurrentUser\\My deposundaki Code Signing sertifikasi.
#                       Bos birakilirsa MCPCORE_SIGNING_THUMBPRINT kullanilir.
#   -RequireSigning     Backend ve final shell imzasizsa build'i durdurur.
#   -AllowUnsignedSmokeFallback
#                       Yalniz paketleme tanisi: WDAC imzasiz backend'i
#                       engellerse kaynak surum kontroluyle devam eder.

param(
    [switch]$SkipTests,
    [switch]$NoObfuscation,
    [switch]$EnableObfuscation,
    [string]$SigningThumbprint = $env:MCPCORE_SIGNING_THUMBPRINT,
    [string]$SigningTimestampUrl = "http://timestamp.digicert.com",
    [switch]$RequireSigning,
    [switch]$AllowUnsignedSmokeFallback
)

$ErrorActionPreference = "Stop"
Set-Location (Split-Path -Parent $PSScriptRoot)
. "$PSScriptRoot\signing.ps1"
if ($NoObfuscation -and $EnableObfuscation) {
    throw "-NoObfuscation ve -EnableObfuscation birlikte kullanilamaz."
}
if ($RequireSigning -and $AllowUnsignedSmokeFallback) {
    throw "Imzali release build'inde unsigned smoke fallback kullanilamaz."
}
# Uyumluluk/hata ayiklama icin korumasiz paket varsayilandir. PyArmor ancak
# acik opt-in ile devreye girer; asagidaki mevcut akis bu bayragi kullanir.
$NoObfuscation = -not $EnableObfuscation
$null = Assert-McpSigningReady -Thumbprint $SigningThumbprint `
    -Required:$RequireSigning

function Get-AppVersion {
    # Tek surum kaynagi: mcpcore\appmeta.py:APP_VERSION. Regex tip annotation'ini
    # (or. `APP_VERSION: Final[str] = "1.8.1"`) de tolere eder; boylece annotation
    # eklense bile build "Surum bulunamadi" demez.
    param([string]$AppmetaPath)
    if (-not (Test-Path $AppmetaPath)) {
        Write-Error "appmeta bulunamadi: $AppmetaPath"
    }
    $m = Select-String -Path $AppmetaPath `
        -Pattern 'APP_VERSION\s*(?::[^=]+)?=\s*"([^"]+)"'
    if (-not $m) {
        Write-Error "Surum bulunamadi: $AppmetaPath icinde APP_VERSION yok."
    }
    return $m.Matches[0].Groups[1].Value
}

function Find-PythonExe {
    $cmd = Get-Command python -ErrorAction SilentlyContinue
    if ($cmd -and $cmd.Source -and (Test-Path $cmd.Source)) {
        return $cmd.Source
    }
    $py = Get-Command py -ErrorAction SilentlyContinue
    if ($py -and $py.Source -and (Test-Path $py.Source)) {
        return $py.Source
    }
    return $null
}

$PythonExe = Find-PythonExe
if (-not $PythonExe) {
    Write-Error "Python bulunamadi (PATH'te python veya py yok)."
}

Write-Host "[0a/6] Python proje bagimliliklari hazirlaniyor..."
& $PythonExe -m pip install --upgrade -e ".[dev]" --quiet --disable-pip-version-check
if ($LASTEXITCODE -ne 0) {
    Write-Error "Proje bagimliliklari kurulurken hata olustu."
}

if (-not $SkipTests) {
    Write-Host "[0b/6] Test suite calistiriliyor (atlamak icin -SkipTests)..."
    & $PythonExe -m pytest tests -q
    if ($LASTEXITCODE -ne 0) {
        Write-Error ("Testler basarisiz; derleme durduruldu. Duzeltip tekrar " +
                     "deneyin ya da bilerek -SkipTests ile gecin.")
    }
}

# ------------------------------------------------------------
# Genel ayarlar
# ------------------------------------------------------------

# TEK-EXE mimarisi: Python backend (PyInstaller, mcp-core-backend.exe) .NET
# WebView2 launcher icine GOMULUR; publish tek bir self-contained exe uretir.
# Backend calismada LocalAppData'ya cikartilip baslatilir (PythonBackendService).
$BackendName = "mcp-core-backend"
$ShellName = "MCP-CORE-Personal"
$EntryFile = "run.py"
$SourcePackage = "mcpcore"

$ProtectedDir = "build\protected"
$TempObfDir = "build\pyarmor_tmp"
$OutputDir = "dist"
# Backend exe gecici staging (smoke + gomme kaynagi); final dagitim TEK exe.
$OutputExe = "$OutputDir\$BackendName.exe"
$ShellProject = "desktop-shell\McpCorePersonal.Desktop.csproj"
$BackendEmbed = "desktop-shell\$BackendName.exe"   # publish'in gomecegi kaynak
$PublishTmp = "$OutputDir\_shellpub"
$SingleExe = "$OutputDir\$ShellName.exe"            # FINAL tek dagitilabilir exe

$IconPath = "assets\icon.ico"

# PyArmor free limitine takilma riskini azaltmak icin byte esigi.
# Daha buyuk .py dosyalari otomatik korumasiz birakilir.
$MaxFreeObfuscateBytes = 250KB

# PyArmor free sende kernel.py icin "out of license" verdi.
# Bu nedenle kernel.py varsayilan olarak korumasiz birakiliyor.
# kernel.py'yi de korumak istersen bu listeden kaldirip dosyayi kucuk modullere bolmelisin.
$AlwaysSkipObfuscation = @(
    "kernel.py"
)

# PyInstaller'a eklenecek data dosyalari.
# Source: protected klasor icindeki kaynak path
# Target: exe icinde gidecegi path
$DataFiles = @(
    @{
        Source = "mcpcore\catalog\curated.json"
        Target = "mcpcore\catalog"
    },
    @{
        # dashboard HTML/CSS/JS ayri dosyalarda; dashboard.py import
        # sirasinda birlestirir. Klasor komple eklenir (templates + static).
        Source = "mcpcore\web"
        Target = "mcpcore\web"
    },
    @{
        Source = "assets\icon.ico"
        Target = "assets"
    },
    @{
        Source = "assets\app-icon-256.png"
        Target = "assets"
    },
    @{
        Source = "assets\icons"
        Target = "assets\icons"
    },
    @{
        Source = "assets\browser"
        Target = "assets\browser"
    }
)

# PyInstaller hidden import listesi.
# PyArmor sonrasi PyInstaller bazi importlari otomatik goremeyebilir.
$HiddenImports = @(
    "webbrowser",
    "subprocess",
    "threading",
    "multiprocessing",
    "asyncio",
    "json",
    "sqlite3",
    "logging",
    "pathlib",
    "urllib",
    "urllib.request",
    "urllib.parse",
    "http",
    "http.server",
    "socket",
    "socketserver",
    "ssl",
    "time",
    "datetime",
    "uuid",
    "hashlib",
    "shutil",
    "tempfile",
    "zipfile",
    "tarfile",
    "platform",
    "signal",
    "queue",
    "concurrent",
    "concurrent.futures",
    "contextlib",
    "dataclasses",
    "typing",
    "importlib",
    "importlib.metadata",
    "pkgutil",
    "ctypes"
)

# ------------------------------------------------------------
# Calisan EXE kontrolu
# ------------------------------------------------------------

# Yalniz bu deponun ciktisini kilitleyen kopyalar engeldir; baska klasore
# kurulu uygulama acik kalabilir. Yolu okunamayan surec guvenli tarafta engeller.
$RepoPrefix = (Get-Location).ProviderPath.TrimEnd('\') + '\'
foreach ($proc in @($BackendName, $ShellName)) {
    $blocking = @(Get-Process $proc -ErrorAction SilentlyContinue | Where-Object {
        -not $_.Path -or
        $_.Path.StartsWith($RepoPrefix, [StringComparison]::OrdinalIgnoreCase)
    })
    if ($blocking.Count -gt 0) {
        Write-Error ("$proc.exe su anda calisiyor. Once tray menusunden " +
                     "'Cikis' ile kapatin, sonra tekrar derleyin.")
    }
}

# ------------------------------------------------------------
# Yardimci fonksiyonlar
# ------------------------------------------------------------

function Find-PyArmorExe {
    $cmd = Get-Command pyarmor -ErrorAction SilentlyContinue
    if ($cmd -and $cmd.Source -and (Test-Path $cmd.Source)) {
        return $cmd.Source
    }

    try {
        $scriptsDir = & $PythonExe -c "import sysconfig; print(sysconfig.get_path('scripts'))"
        if ($scriptsDir) {
            $candidate = Join-Path $scriptsDir "pyarmor.exe"
            if (Test-Path $candidate) {
                return $candidate
            }
        }
    }
    catch {
    }

    $fallbackCandidates = @(
        "$env:LOCALAPPDATA\Python\pythoncore-3.14-64\Scripts\pyarmor.exe",
        "$env:LOCALAPPDATA\Programs\Python\Python314\Scripts\pyarmor.exe",
        "$env:APPDATA\Python\Python314\Scripts\pyarmor.exe",
        "$env:USERPROFILE\AppData\Local\Python\pythoncore-3.14-64\Scripts\pyarmor.exe",
        "$env:USERPROFILE\AppData\Local\Programs\Python\Python314\Scripts\pyarmor.exe"
    )

    foreach ($candidate in $fallbackCandidates) {
        if (Test-Path $candidate) {
            return $candidate
        }
    }

    return $null
}

function Get-RelativePathFromRoot {
    param (
        [string]$FullPath,
        [string]$RootPath
    )

    $resolvedFull = [System.IO.Path]::GetFullPath($FullPath)
    $resolvedRoot = [System.IO.Path]::GetFullPath($RootPath)

    if (-not $resolvedRoot.EndsWith([System.IO.Path]::DirectorySeparatorChar)) {
        $resolvedRoot = $resolvedRoot + [System.IO.Path]::DirectorySeparatorChar
    }

    $rootUri = New-Object System.Uri($resolvedRoot)
    $fileUri = New-Object System.Uri($resolvedFull)

    $relativeUri = $rootUri.MakeRelativeUri($fileUri)
    $relativePath = [System.Uri]::UnescapeDataString($relativeUri.ToString())

    return $relativePath -replace '/', '\'
}

function Invoke-PyArmorSingleFile {
    param (
        [string]$PyArmorExe,
        [string]$SourceFile,
        [string]$ProjectRoot,
        [string]$ProtectedRoot,
        [string]$TempRoot
    )

    $relativePath = Get-RelativePathFromRoot -FullPath $SourceFile -RootPath $ProjectRoot

    $fileName = Split-Path $SourceFile -Leaf
    $fileInfo = Get-Item $SourceFile

    if ($AlwaysSkipObfuscation -contains $fileName) {
        Write-Host "  SKIP  : $relativePath  (listeye alindi)"
        return $false
    }

    if ($fileInfo.Length -gt $MaxFreeObfuscateBytes) {
        $kb = [Math]::Round($fileInfo.Length / 1KB, 1)
        Write-Host "  SKIP  : $relativePath  ($kb KB, free limit risk)"
        return $false
    }

    if (Test-Path $TempRoot) {
        Remove-Item $TempRoot -Recurse -Force
    }

    New-Item -ItemType Directory -Force -Path $TempRoot | Out-Null

    Write-Host "  OBF   : $relativePath"

    # NOT: pyarmor.exe stderr'ine INFO/ERROR yazar. PS 5.1'de bunu dosyaya/akisa
    # yonlendirmek ($ErrorActionPreference=Stop ile) ilk satiri terminating
    # NativeCommandError'a cevirip build'i kirar. Bu yuzden stderr'e DOKUNMA;
    # yalniz stdout'u yut. Trial "out of license" satirlari konsola akar ama
    # zararsizdir (ustteki banner aciklar, -NoObfuscation tamamen susturur).
    & $PyArmorExe gen -O $TempRoot $SourceFile | Out-Null

    if ($LASTEXITCODE -ne 0) {
        # exit!=0 cogunlukla trial "out of license" (BEKLENEN); dosya korumasiz
        # kalir ve build devam eder (hata degil).
        Write-Host "  SKIP  : $relativePath  (PyArmor korumadi -> korumasiz; trial siniri ise normal)"
        return $false
    }

    $obfFile = Join-Path $TempRoot $fileName

    if (-not (Test-Path $obfFile)) {
        Write-Host "  WARN  : $relativePath icin PyArmor cikti dosyasi bulunamadi, korumasiz kalacak."
        return $false
    }

    $targetFile = Join-Path $ProtectedRoot $relativePath
    $targetDir = Split-Path $targetFile -Parent

    New-Item -ItemType Directory -Force -Path $targetDir | Out-Null
    Copy-Item $obfFile $targetFile -Force

    # PyArmor runtime klasoru varsa protected root'a kopyala.
    $runtimeDirs = Get-ChildItem -Path $TempRoot -Directory -Filter "pyarmor_runtime_*" -ErrorAction SilentlyContinue

    foreach ($runtimeDir in $runtimeDirs) {
        $targetRuntimeDir = Join-Path $ProtectedRoot $runtimeDir.Name

        if (Test-Path $targetRuntimeDir) {
            Remove-Item $targetRuntimeDir -Recurse -Force
        }

        Copy-Item $runtimeDir.FullName $targetRuntimeDir -Recurse -Force
    }

    return $true
}

function Copy-BuildData {
    param (
        [object[]]$DataFiles,
        [string]$ProtectedRoot
    )
    foreach ($data in $DataFiles) {
        $targetDir = Join-Path $ProtectedRoot $data.Target
        New-Item -ItemType Directory -Force -Path $targetDir | Out-Null
        if (Test-Path $data.Source -PathType Container) {
            Copy-Item (Join-Path $data.Source "*") $targetDir -Recurse -Force
        } else {
            Copy-Item $data.Source $targetDir -Force
        }
    }
}

function Test-PackagedAssets {
    param([string]$Root)
    $required = @(
        "assets\icon.ico",
        "assets\app-icon-256.png",
        "assets\icons\icon-32.png",
        "assets\icons\icon-256.png",
        "assets\icons\maskable-icon-512.png",
        "assets\browser\chrome.png",
        "assets\browser\firefox.png",
        "assets\browser\edge.png",
        "assets\browser\default.png",
        "mcpcore\catalog\curated.json",
        "mcpcore\web\templates\dashboard.html",
        "mcpcore\web\static\css\app.css",
        "mcpcore\web\static\js\app.js"
    )
    foreach ($rel in $required) {
        $path = Join-Path $Root $rel
        if (-not (Test-Path $path)) {
            Write-Error "Paket asset eksik: $rel"
        }
    }
}

# ------------------------------------------------------------
# [1/6] Derleme araclari
# ------------------------------------------------------------

Write-Host "[1/6] Derleme araclari kuruluyor/guncelleniyor..."

if ($NoObfuscation) {
    & $PythonExe -m pip install --upgrade pyinstaller --quiet --disable-pip-version-check
} else {
    & $PythonExe -m pip install --upgrade pyinstaller pyarmor --quiet --disable-pip-version-check
}

if ($LASTEXITCODE -ne 0) {
    Write-Error "pip kurulumu/guncellemesi hata kodu $LASTEXITCODE ile bitti."
}

# ------------------------------------------------------------
# [2/6] Ikon kontrolu
# ------------------------------------------------------------

Write-Host "[2/6] Ikon kontrol ediliyor..."

if (-not (Test-Path $IconPath)) {
    Write-Host "  Ikon bulunamadi, uretiliyor..."

    if (-not (Test-Path "tools\make_icon.py")) {
        Write-Error "Ikon yok ve tools\make_icon.py bulunamadi."
    }

    & $PythonExe tools\make_icon.py

    if ($LASTEXITCODE -ne 0) {
        Write-Error "Ikon uretimi hata kodu $LASTEXITCODE ile bitti."
    }
}

if (-not (Test-Path $IconPath)) {
    Write-Error "Ikon dosyasi hala bulunamadi: $IconPath"
}

# tum boyutlar + maskable ikonlari uret/dogrula.
# Eksik zorunlu asset varsa build durur (exit 1).
& $PythonExe scripts\generate_icons.py
if ($LASTEXITCODE -ne 0) {
    Write-Error "Icon asset uretimi/dogrulamasi basarisiz (exit $LASTEXITCODE)."
}

# ------------------------------------------------------------
# Kaynak kontrolleri
# ------------------------------------------------------------

if (-not (Test-Path $EntryFile)) {
    Write-Error "Ana giris dosyasi bulunamadi: $EntryFile"
}

if (-not (Test-Path $SourcePackage)) {
    Write-Error "Kaynak paket klasoru bulunamadi: $SourcePackage"
}

foreach ($data in $DataFiles) {
    if (-not (Test-Path $data.Source)) {
        Write-Error "Data dosyasi bulunamadi: $($data.Source)"
    }
}

# ------------------------------------------------------------
# [3/6] PyArmor kontrolu
# ------------------------------------------------------------

Write-Host "[3/6] PyArmor kontrol ediliyor..."

if ($NoObfuscation) {
    $PyArmorExe = $null
    Write-Host "  PyArmor atlandi (-NoObfuscation)."
} else {
    $PyArmorExe = Find-PyArmorExe

    if (-not $PyArmorExe) {
        Write-Error ("PyArmor.exe bulunamadi. Kontrol icin su komutu calistir: " +
                     "python -c `"import sysconfig; print(sysconfig.get_path('scripts'))`"")
    }

    Write-Host "  PyArmor bulundu: $PyArmorExe"

    & $PyArmorExe --version

    if ($LASTEXITCODE -ne 0) {
        Write-Error "PyArmor versiyon kontrolu hata kodu $LASTEXITCODE ile bitti."
    }
}

# ------------------------------------------------------------
# [4/6] Protected klasor hazirla
# ------------------------------------------------------------

Write-Host "[4/6] Protected klasor hazirlaniyor..."

if (Test-Path $ProtectedDir) {
    Remove-Item $ProtectedDir -Recurse -Force
}

if (Test-Path $TempObfDir) {
    Remove-Item $TempObfDir -Recurse -Force
}

New-Item -ItemType Directory -Force -Path $ProtectedDir | Out-Null

# Once tum projeyi protected alana korumasiz kopyala.
# Basarili obfuscate edilen .py dosyalari sonradan bunun uzerine yazilacak.
Copy-Item $EntryFile (Join-Path $ProtectedDir $EntryFile) -Force
Copy-Item $SourcePackage (Join-Path $ProtectedDir $SourcePackage) -Recurse -Force

# Data dosyalarini garanti kopyala.
Copy-BuildData -DataFiles $DataFiles -ProtectedRoot $ProtectedDir
Test-PackagedAssets -Root $ProtectedDir

# ------------------------------------------------------------
# [5/6] PyArmor ile dosya bazli koruma
# ------------------------------------------------------------

Write-Host "[5/6] PyArmor ile uygun dosyalar korunuyor..."
if (-not $NoObfuscation) {
    Write-Host "  Not: PyArmor trial/free buyuk dosyalarda 'out of license' der ve" -ForegroundColor DarkGray
    Write-Host "       o dosyalari korumasiz birakir. Bu BEKLENEN bir durumdur, build" -ForegroundColor DarkGray
    Write-Host "       HATASI DEGILDIR; derleme devam eder. Tamamen temiz/hizli build" -ForegroundColor DarkGray
    Write-Host "       icin: build_exe.bat -NoObfuscation" -ForegroundColor DarkGray
}

$allPyFiles = @()
$allPyFiles += Get-Item $EntryFile
$allPyFiles += Get-ChildItem -Path $SourcePackage -Recurse -File -Filter "*.py"

$obfuscatedCount = 0
$skippedCount = 0

if ($NoObfuscation) {
    $skippedCount = $allPyFiles.Count
    Write-Host "  PyArmor atlandi; tum Python dosyalari korumasiz paketlenecek."
} else {
    foreach ($pyFile in $allPyFiles) {
        $ok = Invoke-PyArmorSingleFile `
            -PyArmorExe $PyArmorExe `
            -SourceFile $pyFile.FullName `
            -ProjectRoot (Split-Path -Parent $PSScriptRoot) `
            -ProtectedRoot $ProtectedDir `
            -TempRoot $TempObfDir

        if ($ok) {
            $obfuscatedCount++
        }
        else {
            $skippedCount++
        }
    }
}

Write-Host ""
Write-Host "  Obfuscate edilen dosya : $obfuscatedCount"
Write-Host "  Korumasiz kalan dosya  : $skippedCount"
Write-Host ""

# PyArmor runtime klasoru protected icinde var mi kontrol et.
$runtimeExists = Get-ChildItem -Path $ProtectedDir -Directory -Filter "pyarmor_runtime_*" -ErrorAction SilentlyContinue

if (-not $NoObfuscation -and -not $runtimeExists -and $obfuscatedCount -gt 0) {
    Write-Error "PyArmor runtime klasoru protected icinde bulunamadi. EXE calismayabilir."
}

# ------------------------------------------------------------
# [6/6] PyInstaller ile EXE
# ------------------------------------------------------------

Write-Host "[6/6] Korumali/kismi korumali koddan EXE derleniyor..."

$buildStart = Get-Date

Push-Location $ProtectedDir

try {
    $pyInstallerArgs = @(
        "--noconfirm",
        "--clean",
        "--onefile",
        "--noconsole",
        "--noupx",
        "--name", $BackendName,
        "--icon", "..\..\$IconPath",
        "--collect-submodules", "mcpcore"
    )

    # Bu EXE son kullaniciya tek basina sunulmaz; .NET WebView2 shell icinde
    # daima --desktop-mode ile calisir. Eski Python UI yolu (pywebview,
    # pythonnet ve transitif paketleri) backend'de hem gereksiz hem de WDAC
    # yuzeyini/boyutu buyutur. Kaynak CLI gelistirme modunda kullanilabilir.
    $pyInstallerArgs += @("--exclude-module", "webview",
                          "--exclude-module", "pythonnet",
                          "--exclude-module", "clr_loader",
                          "--exclude-module", "pystray",
                          "--exclude-module", "PIL",
                          "--exclude-module", "numpy")
    Write-Host "  Legacy pywebview UI backend paketinden cikartildi."

    foreach ($hiddenImport in $HiddenImports) {
        $pyInstallerArgs += "--hidden-import"
        $pyInstallerArgs += $hiddenImport
    }

    foreach ($data in $DataFiles) {
        $pyInstallerArgs += "--add-data"
        $pyInstallerArgs += "$($data.Source);$($data.Target)"
    }

    # PyArmor runtime klasorunu da ekle.
    $runtimeDirs = Get-ChildItem -Path "." -Directory -Filter "pyarmor_runtime_*" -ErrorAction SilentlyContinue
    foreach ($runtimeDir in $runtimeDirs) {
        $pyInstallerArgs += "--add-data"
        $pyInstallerArgs += "$($runtimeDir.Name);$($runtimeDir.Name)"
    }

    $pyInstallerArgs += $EntryFile

    & $PythonExe -m PyInstaller @pyInstallerArgs

    if ($LASTEXITCODE -ne 0) {
        Write-Error "PyInstaller hata kodu $LASTEXITCODE ile bitti; EXE uretilmedi."
    }
}
finally {
    Pop-Location
}

$ProtectedExe = "$ProtectedDir\dist\$BackendName.exe"

if (-not (Test-Path $ProtectedExe)) {
    Write-Error "Derleme basarisiz: $ProtectedExe olusmadi."
}

# Backend exe'yi dist\ altina stage et (smoke testi + gomme kaynagi icin).
New-Item -ItemType Directory -Force -Path $OutputDir | Out-Null
Copy-Item $ProtectedExe $OutputExe -Force

if (-not (Test-Path $OutputExe)) {
    Write-Error "Derleme basarisiz: $OutputExe olusmadi."
}

if ((Get-Item $OutputExe).LastWriteTime -lt $buildStart) {
    Write-Error ("$OutputExe YENILENMEDI. Dosya kilitli olabilir. " +
                 "Calisan kopyalari kapatip tekrar deneyin.")
}

# Gomme ve smoke oncesi backend'i imzala. Shell calisma aninda bu dosyayi
# LocalAppData'ya cikarip baslattigi icin yalniz dis shell'i imzalamak WDAC icin
# yeterli degildir. Imzadan sonra smoke yapmak dagitilacak byte'lari dogrular.
Invoke-McpCodeSign -Path $OutputExe -Thumbprint $SigningThumbprint `
    -TimestampUrl $SigningTimestampUrl -Required:$RequireSigning | Out-Null

# Beklenen surum tek kaynaktan (mcpcore\appmeta.py:APP_VERSION) okunur; EXE
# gercekten bu surumu basiyor mu diye dogrulanir. Boylece sabit/eski bir surum
# string'i ( or. "2.0.0") veya yalniz "X.Y.Z bicimli mi" gevsek kontrolu yerine
# pyproject ile senkron, surum-bagimsiz dogru bir smoke testi yapilir.
$expectedVersion = Get-AppVersion -AppmetaPath "mcpcore\appmeta.py"

# ONEMLI: EXE --noconsole derlendigi icin sys.stdout None'dir; `--version`
# ciktisi pipe'a yazilmaz (smoke hep bos kalirdi). Bunun yerine surumu konsol-
# bagimsiz `--version-file` ile gecici dosyaya yazdirip oradan dogrularuz.
$smokeFile = Join-Path $OutputDir "version-smoke.txt"
Remove-Item $smokeFile -Force -ErrorAction SilentlyContinue
$smokePath = [IO.Path]::GetFullPath($smokeFile)
$smokeProc = $null
$smokeMode = "frozen executable"
try {
    $smokeProc = Start-Process -FilePath ([IO.Path]::GetFullPath($OutputExe)) `
        -ArgumentList @("--version-file", "`"$smokePath`"") `
        -WindowStyle Hidden -PassThru
}
catch {
    if (-not $AllowUnsignedSmokeFallback) {
        throw ("Backend EXE baslatilamadi. Windows Application Control imzasiz " +
               "dosyayi engelliyorsa trusted Authenticode sertifikasi ile release " +
               "derleyin. Asil hata: $($_.Exception.Message)")
    }
    Write-Warning ("Imzasiz backend smoke'u baslatilamadi. Yalniz yerel " +
                   "paketleme tanisi icin kaynak surum kontrolu kullaniliyor; " +
                   "bu artifact'in calistirilabilirligi DOGRULANMADI. Asil hata: " +
                   "$($_.Exception.Message)")
    & $PythonExe $EntryFile --version-file $smokePath
    $smokeCode = $LASTEXITCODE
    $smokeMode = "source fallback (artifact unverified)"
}
if ($smokeProc) {
    if (-not $smokeProc.WaitForExit(30000)) {
        # PyInstaller --noconsole hatalari MessageBox'ta bekleyebilir. Parent+child
        # agacini kapat; build sonsuza dek asili kalmasin.
        & taskkill.exe /PID $smokeProc.Id /T /F 2>$null | Out-Null
        throw "EXE smoke testi 30 saniyede bitmedi (olasi gizli hata penceresi)."
    }
    $smokeCode = $smokeProc.ExitCode
}
$smoke = if (Test-Path $smokeFile) { (Get-Content $smokeFile -Raw).Trim() } else { "" }
Remove-Item $smokeFile -Force -ErrorAction SilentlyContinue
if ($smokeCode -ne 0 -or -not ($smoke -match [regex]::Escape($expectedVersion))) {
    Write-Error ("EXE smoke testi basarisiz (--version-file). Beklenen surum " +
                 "'$expectedVersion', alinan cikti: '$smoke' (cikis $smokeCode)")
}

$backendSize = [Math]::Round((Get-Item $OutputExe).Length / 1MB, 1)

# ------------------------------------------------------------
# [7/7] .NET WebView2 launcher — backend GOMULU tek-exe publish
# ------------------------------------------------------------
Write-Host "[7/7] Backend launcher icine gomulup TEK exe uretiliyor (dotnet)..."

$dotnet = Get-Command dotnet -ErrorAction SilentlyContinue
if (-not $dotnet) {
    Write-Error (".NET SDK (dotnet) bulunamadi. .NET 8+ SDK kurun: " +
                 "https://dotnet.microsoft.com/download")
}
if (-not (Test-Path $ShellProject)) {
    Write-Error "Shell projesi bulunamadi: $ShellProject"
}

# Backend exe'yi gomme kaynagi olarak shell projesine kopyala (csproj
# Exists() kosuluyla EmbeddedResource yapar). Build sonu temizlenir.
Copy-Item $OutputExe $BackendEmbed -Force

# Onceki publish kalintisini temizle (eski/gomulmemis exe karismasin).
if (Test-Path $PublishTmp) { Remove-Item $PublishTmp -Recurse -Force }
# framework-dependent (boyut icin; hedefte .NET Desktop Runtime gerekir, installer
# kontrol eder). RollForward=Major csproj'de. (Sikistirma yalniz self-contained'da
# desteklenir -> kullanilmaz; framework-dependent zaten ~30MB.)
# EnableCompressionInSingleFile=false ACIK verilir: framework-dependent publish'te
# tek-dosya sikistirma NETSDK1176 ("Compression ... only supported when publishing a
# self-contained application") ile patlar; csproj/global props ileride sikistirmayi
# acsa bile bu bayrak hatayi onler.
& $dotnet publish $ShellProject -c Release -r win-x64 --self-contained false `
    -p:Version=$expectedVersion -p:FileVersion="$expectedVersion.0" `
    -p:PublishSingleFile=true -p:IncludeNativeLibrariesForSelfExtract=true `
    -p:EnableCompressionInSingleFile=false `
    -p:DebugType=none -p:DebugSymbols=false -o $PublishTmp
$publishCode = $LASTEXITCODE

# Gomme kaynagini her durumda temizle (repo'da kalmasin).
Remove-Item $BackendEmbed -Force -ErrorAction SilentlyContinue

if ($publishCode -ne 0) {
    Write-Error ".NET launcher publish basarisiz (dotnet publish)."
}
$pubExe = Join-Path $PublishTmp "$ShellName.exe"
if (-not (Test-Path $pubExe)) {
    Write-Error "Launcher exe olusmadi: $pubExe"
}

# TEK exe'yi dist\ kokune al; staging/temp dosyalari temizle.
Copy-Item $pubExe $SingleExe -Force
Remove-Item $PublishTmp -Recurse -Force -ErrorAction SilentlyContinue
Remove-Item $OutputExe -Force -ErrorAction SilentlyContinue          # backend staging
Remove-Item "$OutputExe.sha256" -Force -ErrorAction SilentlyContinue

if (-not (Test-Path $SingleExe)) {
    Write-Error "Tek exe olusmadi: $SingleExe"
}
if ((Get-Item $SingleExe).LastWriteTime -lt $buildStart) {
    Write-Error "$SingleExe YENILENMEDI. Calisan kopyalari kapatip tekrar deneyin."
}


Invoke-McpCodeSign -Path $SingleExe -Thumbprint $SigningThumbprint `
    -TimestampUrl $SigningTimestampUrl -Required:$RequireSigning | Out-Null

# Final dagitim byte'larini smoke et: outer .NET shell -> gomulu backend
# cikarma -> backend CLI. Bu embedding ve launcher regresyonlarini da yakalar.
$shellSmokeFile = Join-Path $OutputDir "shell-version-smoke.txt"
Remove-Item $shellSmokeFile -Force -ErrorAction SilentlyContinue
$shellSmokePath = [IO.Path]::GetFullPath($shellSmokeFile)
$shellSmokeProc = $null
$shellSmokeMode = "final shell executable"
try {
    $shellSmokeProc = Start-Process -FilePath ([IO.Path]::GetFullPath($SingleExe)) `
        -ArgumentList @("--version-file", "`"$shellSmokePath`"") `
        -WindowStyle Hidden -PassThru
}
catch {
    if (-not $AllowUnsignedSmokeFallback) {
        throw "Final shell smoke baslatilamadi: $($_.Exception.Message)"
    }
    Write-Warning ("Final imzasiz shell smoke'u baslatilamadi; artifact " +
                   "calistirilabilirligi dogrulanmadi: $($_.Exception.Message)")
    $shellSmokeMode = "not run (unsigned artifact blocked)"
}
if ($shellSmokeProc) {
    if (-not $shellSmokeProc.WaitForExit(30000)) {
        & taskkill.exe /PID $shellSmokeProc.Id /T /F 2>$null | Out-Null
        throw "Final shell smoke testi 30 saniyede bitmedi."
    }
    $shellSmoke = if (Test-Path $shellSmokeFile) {
        (Get-Content $shellSmokeFile -Raw).Trim()
    } else { "" }
    if ($shellSmokeProc.ExitCode -ne 0 -or
            -not ($shellSmoke -match [regex]::Escape($expectedVersion))) {
        # WDAC outer shell'i baslatip gomulu imzasiz backend'i cikarma aninda
        # engelleyebilir. Start-Process bu durumda hata firlatmaz; shell bos
        # version dosyasi ve exit 1 ile doner. Acik unsigned diagnostic switch
        # bu ikinci engelleme bicimini de kapsar. Imzali release bu kola giremez.
        if (-not $AllowUnsignedSmokeFallback) {
            throw ("Final shell smoke basarisiz. Beklenen '$expectedVersion', " +
                   "alinan '$shellSmoke' (cikis $($shellSmokeProc.ExitCode)).")
        }
        Write-Warning ("Final imzasiz shell smoke'u tamamlanamadi; artifact " +
                       "calistirilabilirligi dogrulanmadi. Beklenen " +
                       "'$expectedVersion', alinan '$shellSmoke' " +
                       "(cikis $($shellSmokeProc.ExitCode)).")
        $shellSmokeMode = "not verified (unsigned artifact blocked or failed)"
    }
}
Remove-Item $shellSmokeFile -Force -ErrorAction SilentlyContinue

$shellSize = [Math]::Round((Get-Item $SingleExe).Length / 1MB, 1)
$shaShell = (Get-FileHash -Path $SingleExe -Algorithm SHA256).Hash
"$shaShell  $ShellName.exe" | Out-File -FilePath "$SingleExe.sha256" -Encoding ascii

Write-Host ""
Write-Host "[TAMAM]"
Write-Host ""
Write-Host "  TEK exe   : $SingleExe ($shellSize MB)  (backend gomulu)"
Write-Host "  SHA256    : $shaShell"
Write-Host "  Backend   : gomulu (calismada LocalAppData'ya cikar) ($backendSize MB)"
Write-Host "  Smoke     : $smoke"
Write-Host "  Smoke modu: $smokeMode"
Write-Host "  Shell smoke: $shellSmokeMode"
Write-Host "  Calistir  : $SingleExe"
Write-Host ""
Write-Host "Koruma ozeti (backend):"
Write-Host "  Obfuscate edilen dosya : $obfuscatedCount"
Write-Host "  Korumasiz kalan dosya  : $skippedCount"
Write-Host ""
Write-Host "Not:"
Write-Host "  Setup uretmek icin: scripts\build_installer.ps1"
Write-Host "  kernel.py su an korumasiz birakiliyor (PyArmor free limiti)."
Write-Host ""
