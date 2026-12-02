@echo off
chcp 65001 >nul
set "FHN_DIR=%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -Command "$c=[IO.File]::ReadAllText((Join-Path $env:FHN_DIR 'install.ps1'),[Text.Encoding]::UTF8); & ([ScriptBlock]::Create($c))"
echo.
pause
