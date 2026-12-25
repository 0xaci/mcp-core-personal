@echo off
rem MCP-CORE Personal - Power-Boost EXE derleme (cift tikla ya da terminalden calistir)
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0build_boost.ps1"
pause
