# Windows 使用说明

从 [GitHub Releases](https://github.com/HandsomeDong/ClipLab/releases/latest) 下载适合 Windows x64 的版本。安装版与便携版共用当前用户的配置和任务记录，同一时间只需运行一份。

- 安装版以 `Windows-x64-Setup.exe` 结尾，双击安装。
- 便携版以 `Windows-x64.zip` 结尾，完整解压后运行 `ClipLab.exe`。请保留同目录下的资源和子目录。
- 发布包内置 Python 后端和 FFmpeg。可选 STTN 权重和 PyTorch 运行环境单独配置。
- 当前未做 Windows 代码签名。请核对下载来源和对应版本的 `SHA256SUMS.txt`。

## 平台登录

在“设置 → 平台登录”点击抖音或快手的“扫码登录”，在官网点“登录”并按提示扫码确认。窗口关闭后，桌面端会自动使用加密保存在本机的登录信息。平台可能要求额外验证。

“切换手填”可删除该平台在本机的扫码信息，并恢复之前手填的 Cookie。手填内容沿用明文自动保存，留空时尝试免登录下载。请勿分享应用数据目录。手机任务不会使用这两种登录信息。

## 手机提交

在“设置 → 手机提交”开启局域网访问，然后在同一可信子网的手机浏览器中打开显示的 `http://…:8765/remote`。访问结束后关闭开关。

如浏览器无法连接，请先确认地址、端口和网络隔离设置。可选的 `Allow-ClipLab-LAN.cmd` 需要管理员权限，执行后会为同目录的 `ClipLab.exe` 创建 Windows 防火墙入站规则，允许专用和公用网络配置下的本地子网访问 TCP 8765。该脚本不会自动执行。关闭应用内的开关会停止监听，防火墙规则会保留。

## 本地开发与打包

本机的 `windows-env.cmd` 优先使用项目内的 `.tools/node-v22.16.0-win-x64` 以及用户目录安装的 uv，其他电脑也可将 Node.js 22 和 uv 加入 PATH。在项目根目录用命令提示符运行

```bat
call windows-env.cmd
npm ci
uv sync --project backend --locked --python 3.12 --extra dev
```

双击 `start-windows.cmd` 启动开发环境，双击 `package-windows.cmd` 生成安装版和便携版，输出目录为 `release/`。本地可直接运行 `release/win-unpacked/ClipLab.exe`。

自动构建及发版步骤见 [README](README.md#自动打包与发布)。
