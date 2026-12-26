# ClipLab

[English README](./README_EN.md)

ClipLab（七里翔短视频下载工具）适用于 Windows 和 macOS。它支持从分享文案中提取链接、批量下载获准保存的视频，也可以为本地视频框选去水印区域。桌面端使用 Electron、React 和 TypeScript，后端使用 FastAPI。

> **项目用途与使用责任**
>
> 我通过 ClipLab 分享跨平台桌面开发和视频处理的实践经验。**本项目仅供学习与技术交流，不以营利为目的。**
>
> 下载、处理或传播作品前，请自行确认已取得必要授权。**使用者须依法承担因自身违法、违规或侵权行为产生的相应责任。** 详见[使用须知与权益反馈](#使用须知与权益反馈)。

[下载最新版本](https://github.com/HandsomeDong/ClipLab/releases/latest) · [查看自动构建](https://github.com/HandsomeDong/ClipLab/actions/workflows/desktop-release.yml) · [发布流程](#自动打包与发布)

| 系统 | 文件名后缀 | 使用方法 |
| --- | --- | --- |
| Windows x64 | `Windows-x64-Setup.exe` | 双击安装 |
| Windows x64 便携版 | `Windows-x64.zip` | 完整解压，运行 `ClipLab.exe` |
| Apple 芯片 Mac | `macOS-arm64.dmg` | 打开磁盘映像，将 ClipLab 拖入“应用程序” |
| Intel Mac | `macOS-x64.dmg` | 打开磁盘映像，将 ClipLab 拖入“应用程序” |

成品内置 Python 后端和 FFmpeg，无需安装开发环境。Windows 未做代码签名，macOS 为临时签名，未经 Apple 公证，系统可能提示无法验证开发者。请从本项目的 Release 下载，并用随附的 `SHA256SUMS.txt` 核对文件。

## 界面预览

![ClipLab Preview](./docs/images/app-preview.png)

## 功能概览

- 支持从整段分享文案中提取真实视频链接
- 当前支持平台：`抖音`、`快手`
- 桌面端支持批量输入下载
- 点击“添加链接”可增加输入框，支持 Ctrl / ⌘ + Enter 提交
- 支持“粘贴”按钮直接读取系统剪贴板
- 下载文件名优先使用作品标题
- 标题超过 `10` 个汉字时自动截断
- 同名文件自动避让，避免覆盖
- 抖音和快手均可通过官网扫码登录，也可手动填写 Cookie
- 支持本地视频手动框选区域去水印
- 支持在可信局域网用手机打开 `/remote` 提交下载任务并查看进度
- SQLite 持久化任务和日志，SSE 实时推送任务状态

## 当前实现边界

- 下载链路目前只实现了抖音、快手单作品下载
- 登录信息仅供桌面端使用。登录后仍须遵守平台对作品设置的访问权限。
- 基础版本使用内置时序修复，不包含可选的 PyTorch 环境和模型权重

## 使用须知与权益反馈

- **遵守平台规则。** 请遵守适用法律和相关平台协议，包括[《抖音用户服务协议》](https://www.douyin.com/draft/douyin_agreement/douyin_agreement_user.html?id=6773906068725565448)和[《快手软件许可及服务协议》](https://www.kuaishou.com/about/policy?tab=protocol)。使用前请确认平台允许相应的访问和下载方式，未经许可不得自动采集平台内容。
- **维护系统安全。** 不得绕过身份验证、访问控制或下载限制，不得非法侵入、控制或破坏他人的计算机信息系统。遇到拒绝访问或限流提示时，请停止相关请求，不得通过高频访问或反复重试干扰平台正常运行。
- **保护账号与数据。** 仅使用本人的账号和登录凭据。不得擅自获取、使用或披露他人的 Cookie、个人信息或非公开数据。
- **尊重创作者。** 即使作品公开可见，也请仅下载和处理自己的作品或已获相应授权的内容。未经许可，请勿移除他人的水印、署名或版权标识，也请勿转载、搬运或转售他人作品。
- **仅供学习交流。** 请勿利用本项目提供付费解析、收费代下载等商业服务。

如您是权利人，认为本项目涉及侵权，请通过 [GitHub Issues](https://github.com/HandsomeDong/ClipLab/issues) 提供相关公开链接和简要说明，以便核查处理。Issues 公开可见，请勿上传 Cookie、登录二维码、身份证件或其他敏感信息。

## 技术栈

- 桌面端：`Electron`、`React 18`、`TypeScript`、`Vite`
- 后端：`Python 3.12`、`FastAPI`
- 依赖工具：`uv`、`ffmpeg`、`curl`
- 数据存储：`SQLite`

## 源码开发依赖

建议安装以下依赖：

- `Node.js 22+`
- `Python 3.12+`
- `uv`
- `ffmpeg`
- `curl`

在 macOS 上可直接使用 Homebrew：

```bash
brew install node@22 python@3.12 uv ffmpeg curl
```

如果你希望 `npm run dev:clean` 能自动检查并回收占用端口的旧进程，系统里还需要有 `lsof`。macOS 通常自带。

## 快速开始

### 1. 安装前端依赖

```bash
npm ci
```

### 2. 安装后端依赖

```bash
uv sync --project backend --locked --python 3.12 --extra dev
```

如果你还想启用更完整的 STTN 推理运行时，再额外安装：

```bash
uv sync --project backend --extra dev --extra sttn
```

### 3. 启动桌面开发环境

```bash
npm run dev
```

这会同时启动：

- 前端构建监听
- 本地 FastAPI 后端
- Electron 编译监听
- Electron 桌面应用

### 4. 局域网模式启动

如果你希望手机或其他设备访问本机的提交页：

```bash
npm run dev:lan
```

这个模式会让完整的开发后端监听 `0.0.0.0:8765`，仅限可信的开发网络使用。正常使用发行版时，在“设置”中开启手机提交即可。

### 5. 手动清理开发残留进程

```bash
npm run stop
```

## 常用命令

```bash
npm run dev
npm run dev:lan
npm run lint
npm run test:desktop
npm run build
npm run package
npm run stop
uv run --project backend --locked --extra dev python -m pytest -q backend/tests
```

## 使用说明

### 下载视频

1. 打开桌面端的“链接下载”页
2. 选择输出目录
3. 将分享文案或真实链接粘贴到输入框
4. 如需批量下载，点击“添加链接”继续增加输入框，每框一条
5. 如需直接读取系统剪贴板，点击“粘贴”
6. 点击“开始下载”或按 Ctrl / ⌘ + Enter
7. 在“任务列表”按状态筛选任务，也可在首页“最近任务”点击已完成的条目，打开文件夹

支持的输入形式包括：

- 纯链接
- 抖音分享文案
- 快手分享文案
- 一段话里夹带一个有效视频链接的文本

### 平台登录

对于允许下载且无需登录的作品，可以跳过此步骤。需要登录时，打开 **设置 → 平台登录**，分别管理抖音和快手。

1. 点击对应平台的 **扫码登录**，在官网点击“登录”，选择扫码并用手机确认。遇到安全验证时按官网提示完成。
2. 检测成功后，弹窗会关闭，设置页显示“已自动填写”。登录已完成而窗口仍未关闭时，可点 **检测登录**。取消或五分钟超时会保留原记录。
3. **重新扫码** 可以更新登录。选择 **切换手填 → 移除并切换** 会删除本机扫码记录，之前手填的 Cookie 会重新生效。手填框留空时使用未登录模式。

![平台登录设置示例，使用模拟数据](./docs/images/platform-login.png)

扫码窗口使用独立的临时会话。ClipLab 通过系统加密服务将登录信息保存到当前用户应用数据目录下的 `logins/`，不会读取其他浏览器的 Cookie。**手填的 Cookie 保留原来的明文自动保存方式**，眼睛图标只控制显示。请勿分享 `config.json` 或应用数据目录。安装版和便携版共用同一用户的设置。

桌面端只向本机后端提交登录信息。解析和下载时按平台匹配 HTTPS 地址，跳转到无关域名时不携带登录信息。手机提交的任务不使用桌面端的 Cookie。扫码方式、额外验证和作品可见范围由平台决定。平台提前撤销登录时，请重新扫码。

### 去水印

1. 打开“去水印”页
2. 选择本地视频
3. 在预览区拖动框选水印区域
4. 点击“创建去水印任务”

### 手机 / 局域网提交

1. 打开安装版或便携版，在“设置 → 手机提交”中打开“允许局域网访问”。
2. 让手机与电脑处于同一可信子网，在手机浏览器输入界面显示的完整 `http://…:8765/remote` 地址。
3. 粘贴抖音或快手分享文案，点击“提交到电脑”。视频保存到电脑设置的下载目录。

开关默认关闭，开启状态会保存。同一子网内的设备可提交下载，请在离开可信网络前关闭。Windows 防火墙排查见 [Windows 使用说明](WINDOWS.md)。

## 文件命名规则

- 文件名优先使用作品标题
- 会自动清理文件系统非法字符
- 如果标题不超过 `10` 个汉字，直接使用标题
- 如果标题超过 `10` 个汉字，截到第 `10` 个汉字为止
- 如果标题为空，则回退为 `<platform>_<resolvedId>.mp4`
- 如果同名文件已存在，则自动追加 ` (2)`、` (3)` 这类后缀

## 项目结构

```text
ClipLab/
├─ electron/                    # Electron 主进程与 preload
├─ src/                         # React 渲染层与共享类型
├─ backend/
│  ├─ cliplab_backend/
│  │  ├─ services/              # 平台解析、下载、任务、模型、去水印逻辑
│  │  ├─ storage/               # SQLite 持久化
│  │  └─ main.py                # FastAPI 入口
│  └─ tests/                    # 后端测试
├─ scripts/                     # 开发辅助脚本
├─ docs/                        # README 预览图等文档资源
├─ app-data/                    # 运行期生成的数据目录（已忽略）
└─ tmp/                         # 本地参考项目目录（已忽略）
```

## 图标放置位置

请将你的软件图标放到：

- `public/assets/icons/app-icon.png`

当前程序会优先用这张图作为：

- 左上角品牌图标
- Electron 窗口图标
- macOS Dock 图标

正式打包时，脚本会基于这张 PNG 自动生成：

- macOS 所需的 `.icns`
- Windows 所需的 `.ico`

因此你只需要维护这一张源图即可。

## 环境变量

后端支持以下环境变量：

- `CLIPLAB_APP_DATA`
  - 指定应用数据目录
- `CLIPLAB_BACKEND_URL`
  - 覆盖桌面端连接的后端地址
- `CLIPLAB_FFMPEG_PATH`
  - 指定 `ffmpeg` 可执行文件路径
- `CLIPLAB_STTN_AUTO_MODEL_URL`
  - 配置 `sttn_auto` 模型下载地址
- `CLIPLAB_LAMA_MODEL_URL`
  - 配置 `lama` 模型下载地址
- `CLIPLAB_PID_FILE`
  - 指定后端 PID 文件位置

开发环境默认写入仓库下的 `app-data/`，发行版写入 Electron 的用户数据目录。数据包括

- `cliplab.sqlite3`
- `logs/`
- `models/`
- 默认输出目录 `ClipLab/`

## 测试与校验

### TypeScript 类型检查和桌面登录测试

```bash
npm run lint
npm run test:desktop
```

### 后端测试

```bash
uv run --project backend --locked --extra dev python -m pytest -q backend/tests
```

## 自动打包与发布

工作流位于 [desktop-release.yml](.github/workflows/desktop-release.yml)。

- 推送到 `main` 或从 Actions 手动运行 **Desktop packages** 会生成测试包，保留 7 天。
- 推送形如 `v0.1.1` 的 Git 标签时，工作流先检查标签是否与 `package.json` 的 `version` 一致。
- 若 `main` 上同一提交已通过本工作流的全部检查，且三个构建包均未过期，标签会直接发布这批已验证的文件。否则会重新构建。遇到 GitHub 没有分配到 Mac 主机时，可在 Actions 中单独重试未完成的任务。
- 三台原生运行器分别执行依赖还原、类型检查、桌面登录测试、后端测试、图标生成、PyInstaller 和 electron-builder 打包。验证脚本从 ZIP / DMG 启动包内后端，使用临时数据目录和随机本地端口，提交中文路径的测试视频并检查输出画面和音轨能否解码。
- 三项全部成功后，独立的发布任务核对标签指向和四个文件，再附加 SHA-256 清单，一次性发布 GitHub Release。构建任务只有仓库读取权限，发布任务使用 GitHub 自动提供的 `GITHUB_TOKEN`，无需个人令牌。

例如，从 `0.1.1` 发布下一个补丁版本时，先更新版本并推送代码。

```bash
npm version patch --no-git-tag-version
git add package.json package-lock.json
git commit -m "chore: prepare v0.1.2"
git push origin main
```

确认该提交在 Actions 的三个构建均通过后，在同一提交上执行

```bash
git tag v0.1.2
git push origin v0.1.2
```

网络等临时故障可在 Actions 重试。若需要改代码，请修复后使用新版本号，保留已发布的版本和标签。

## 本地打包

先按快速开始安装依赖，在目标系统和目标 CPU 架构上运行。脚本会自动构建渲染层、Electron 主进程和原生 Python 后端。首次执行需要联网。

| 命令 | 产物 |
| --- | --- |
| `npm run package:win` | `release/` 下的 NSIS 安装程序、便携 ZIP 和 `win-unpacked/` |
| `npm run package:mac` | `release/` 下对应架构的 DMG |
| `npm run package` | 自动选择本机平台 |

打包完成后，在 Windows x64 上可执行下列命令复查便携包。Mac 上验证临时签名包时，根据架构选择 `arm64` 或 `x64`，构建前需在 shell 中设置 `CSC_IDENTITY_AUTO_DISCOVERY=false`。

```bash
uv run --project backend --locked python scripts/verify-package.py x64
```

- 应用图标取自 `public/assets/icons/app-icon.png`，建议使用至少 1024 × 1024 的正方形 PNG。
- 下载链路会调用系统的 `curl`。高级模型另需安装运行环境和权重。
- 如果去水印时音轨合并失败，任务会保留静音结果，并在任务列表和日志中显示警告。

## 故障排查

### 1. `ffmpeg` 找不到

- 确认系统已安装 `ffmpeg`
- 或通过 `CLIPLAB_FFMPEG_PATH` 指定路径

### 2. 抖音解析失败

- 如果平台拒绝访问、提示限流或作品可见范围受限，请停止请求。若只是网络中断，可在连接恢复后重试。
- 平台允许下载但要求登录时，请在设置页为抖音扫码登录，或手动填写本人账号的 Cookie。

### 3. 端口 `8765` 被占用

```bash
npm run stop
```

如果还不行，检查是否有其他服务占用了 `8765`。

### 4. 局域网访问不到 `/remote`

- 发行版确认“允许局域网访问”已开启，开发版确认使用 `npm run dev:lan`
- 确认设备处于同一局域网
- 确认本机防火墙没有拦截 `8765`
