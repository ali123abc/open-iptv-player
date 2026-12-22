@echo off
rem Trial: run Open IPTV Player as a web page for an iPad on the same Wi-Fi.
rem Double-click, type a passcode, then open the address it prints in Safari.
cd /d "%~dp0.."
where uv >nul 2>nul || powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
set "PATH=%USERPROFILE%\.local\bin;%PATH%"
set /p OIP_PASSCODE=Choose a passcode for the iPad: 
uv run python -m iptv_app.web
pause
