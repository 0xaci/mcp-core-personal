@echo off
rem MCP-CORE Personal - dagitilabilir Setup EXE derleme (cift tikla ya da terminalden)
rem Once build_exe.ps1 (dist\app\: launcher + backend) sonra Inno Setup paketler.
rem Cikti: dist\MCP-CORE-Personal-Setup-<surum>.exe
rem Gereksinim: Python + .NET 8+ SDK (dotnet) + Inno Setup 6 (ISCC).
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0build_installer.ps1" %*
if errorlevel 1 (
    echo.
    echo [HATA] Setup derlemesi basarisiz oldu - yukarisindaki hataya bakin.
    pause
    exit /b 1
)
pause
