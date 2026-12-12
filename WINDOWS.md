# Windows 使用说明

- 安装包：`release/ClipLab Setup 0.1.0.exe`。
- 免安装运行：`release/win-unpacked/ClipLab.exe`，必须保留整个 win-unpacked 文件夹。
- 源码开发：双击 `start-windows.cmd`。
- 重新打包：双击 `package-windows.cmd`，输出到 release。

本机项目使用 `.tools/node-v22.16.0-win-x64` 的 Node.js 22，以及 uv 管理的 Python 3.12 和 backend/.venv，不替换系统 Node.js 12 / Python 3.8。
安装包内置 Python 后端和 FFmpeg。可选 STTN 模型及 torch 不包含在基础安装包中。
开发环境依赖还原：先运行 windows-env.cmd，再运行 npm ci 和 uv sync --project backend --python 3.12 --extra dev。

Windows 适配：避免直接 spawnSync 调用 .cmd；使用 Node 执行构建工具入口；隐藏后端控制台窗口；安装包输出目录独立于前端 dist。
