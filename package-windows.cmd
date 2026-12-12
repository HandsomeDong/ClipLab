@echo off
call "%~dp0windows-env.cmd"
call npm run package:win
pause
