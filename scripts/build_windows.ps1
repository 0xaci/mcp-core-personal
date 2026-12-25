# Ince sarmalayici: Windows EXE derlemesini calistirir (scripts\build_exe.ps1).
# Tum parametreler (or. -SkipTests, -NoObfuscation) oldugu gibi gecirilir.
$ErrorActionPreference = "Stop"
& (Join-Path $PSScriptRoot "build_exe.ps1") @args
