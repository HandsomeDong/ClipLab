@echo off
set "PATH=%~dp0.tools\node-v22.16.0-win-x64;%APPDATA%\Python\Python38\Scripts;%PATH%"
cd /d "%~dp0"
if not defined ELECTRON_MIRROR set "ELECTRON_MIRROR=https://npmmirror.com/mirrors/electron/"
if not defined ELECTRON_BUILDER_BINARIES_MIRROR set "ELECTRON_BUILDER_BINARIES_MIRROR=https://npmmirror.com/mirrors/electron-builder-binaries/"
