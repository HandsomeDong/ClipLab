@echo off
setlocal
set "CLIPLAB_EXE=%~dp0ClipLab.exe"
if not exist "%CLIPLAB_EXE%" exit /b 1
powershell.exe -NoProfile -Command "$ErrorActionPreference='Stop'; $name='ClipLab-Remote-LAN-8765'; $rule=Get-NetFirewallRule -Name $name -ErrorAction SilentlyContinue; if ($rule) { $rule | Remove-NetFirewallRule }; New-NetFirewallRule -Name $name -DisplayName 'ClipLab Remote LAN 8765' -Program $env:CLIPLAB_EXE -Direction Inbound -Action Allow -Protocol TCP -LocalPort 8765 -RemoteAddress LocalSubnet -Profile Private,Public | Select-Object Name,Enabled"
if errorlevel 1 (echo Please run as administrator.) else (echo ClipLab LAN rule enabled.)
pause
