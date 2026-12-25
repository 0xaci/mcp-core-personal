@echo off
rem MCP-CORE Personal - uygulama EXE derleme (cift tikla ya da terminalden calistir)
rem ExecutionPolicy kisitina takilmadan PowerShell betigini calistirir.
rem Cikti: TEK exe -> dist\MCP-CORE-Personal.exe
rem        (.NET WebView2 launcher + gomulu Python backend, self-contained).
rem Gereksinim: Python (PyInstaller/PyArmor) + .NET 8+ SDK (dotnet).
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0build_exe.ps1" %*
if errorlevel 1 (
    echo.
    echo [HATA] EXE derlemesi basarisiz oldu - yukarisindaki hataya bakin.
    pause
    exit /b 1
)
pause
