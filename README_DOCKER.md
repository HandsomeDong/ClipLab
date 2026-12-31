# ClipLab Web · 群晖 Docker 部署

在家庭局域网内用 iPhone、安卓或电脑提交分享文案。NAS 负责下载，提交成功后可关闭浏览器。Web 版独立运行，桌面端无需开机。仅保存你有权下载、平台允许保存的作品。

适用于群晖 DS225+ 或其他支持 Linux AMD64 容器的主机。群晖请先安装 Container Manager。下载任务、登录状态和配置与桌面版相互独立。

| 部署方式 | 获取镜像和配置 | 适用场景 |
| --- | --- | --- |
| 在线拉取 | [在线 Compose 模板](https://github.com/HandsomeDong/ClipLab/blob/main/deploy/docker-compose.yml) 默认使用 `ghcr.io/handsomedong/cliplab-web:latest` | NAS 可以访问 GHCR，并且有镜像读取权限 |
| 离线导入 | 在 [ClipLab Web AMD64](https://github.com/HandsomeDong/ClipLab/actions/workflows/web-docker.yml) 的成功运行页面下载 Artifacts 中的 `ClipLab-Web-…-amd64`，解压后使用包内的 YAML 和 tar | NAS 不方便直连 GHCR，或想保留可随时回退的副本 |

新项目从第 1 节开始。已有项目请直接看[升级与回退](#升级与回退)，保留现有端口、目录、用户和认证设置。GitHub 负责打包和发布，更新 NAS 由你手动执行。

## 1. 准备群晖目录

1. 在 File Station 新建项目文件夹，例如 `/volume1/docker/cliplab`。在它下面创建 `data` 和 `keys` 两个文件夹。项目目录限管理员和运行账户访问。
2. 找到原有的素材文件夹，在属性里查看实际绝对路径。例如 `/volume2/创作/视频 素材`。无需移动或复制素材。不要把整个存储空间、整个共享盘、项目目录或其父目录授权给容器。
3. 准备一个有以上三个目录读写权限的非管理员账户。确认它在父目录有穿越权限，在目标目录可创建、重命名和移除临时文件。可以在 DSM 任务计划中以该用户运行一次 `id`，查看输出中的 uid 和 gid。已有终端也可执行 `id 用户名`。以下数字仅为示例。
4. 将所选部署方式对应的 `docker-compose.yml` 放在项目文件夹下，确保它与 `data`、`keys` 同级。不要把数据库和密钥放入素材目录，也不要将数据库放在电脑挂载的 SMB 盘。

## 2. 修改配置文件开头的三项

直接编辑前三个以 `x-` 开头的配置值即可，保留 & 后面的锚点名。以下三行可整体替换原文件中对应的三行，示例使用家庭 Wi-Fi 直连。

```yaml
x-media-path: &media-path "/volume2/创作/视频 素材"
x-user: &user "1032:100"
x-web-port: &web-port "192.168.1.50:9999:8765"
```

| 配置 | 应填写的内容 |
| --- | --- |
| `x-media-path` | 你已有素材文件夹的群晖绝对路径。保留引号，支持中文和空格。容器内固定为 `/downloads` |
| `x-user` | 上一步取得的实际 UID:GID，模板中的 10001:10001 只是占位 |
| `x-web-port` | 依次填写群晖内网 IPv4、群晖端口和容器端口。手机使用中间的端口，默认 `9999`。最后的 `8765` 只在容器内使用，保持不变 |

也可保留 YAML 原样，复制 `.env.example` 为同目录的 `.env` 并填写 `CLIPLAB_MEDIA_PATH`、`CLIPLAB_USER`、`CLIPLAB_BIND_IP` 和 `CLIPLAB_PORT`。如果文件夹名称含有美元符号，在 YAML 字面量里将它写为两个美元符号。

**默认监听地址 127.0.0.1 供群晖本机反向代理使用。手机直连时一定要改为群晖的实际内网 IP。** 只准家庭网段访问，不开放路由器端口转发。HTTP 直连会明文传输请求和登录凭据，推荐日常使用 HTTPS。

### 使用 DSM 内网 HTTPS（推荐）

保留 `127.0.0.1:9999:8765`，在 DSM「控制面板 → 登录门户 → 高级 → 反向代理服务器」中，将你自己的内网 HTTPS 域名转发到 `http://127.0.0.1:9999`，配置手机信任的证书和仅允许家庭网段的访问规则。让手机在内网能解析此域名。在 YAML 的 environment 内把 `CLIPLAB_ORIGIN` 设为浏览器实际访问的 HTTPS 来源，例如 `"https://clip.example.com"`。包括非默认端口，不带路径。配置后用相同地址打开网页。不要将仅绑定地址当作唯一访问控制。

### 家庭内网免登录

在 `services.cliplab.environment` 下将 `CLIPLAB_AUTH` 设置为 `"none"`，或在通用模板同目录的 `.env` 写入 `CLIPLAB_AUTH=none`。保存配置并重新构建项目后，直接打开下载页即可。手机无需初始化码、访问密码或登录 Cookie。需要平台登录的作品可到「设置 → 平台登录」扫码，也可手填 Cookie。

所有能访问该端口的设备都能查看任务、发起下载和修改设置。仅在受信任的家庭内网启用，避免公开转发端口。免登录会移除上次未使用的初始化码，保留已有密码、平台配置、素材和任务。通用模板默认使用 `password`，切回此模式后，已有密码继续有效，未设置密码的安装会生成新的初始化码。

## 3. 获取镜像并启动

### 在线拉取

在线模板里的两个服务共用 `x-image` 和 `x-pull-policy`。默认使用 `latest` 和 `always`，执行 Compose 部署时拉取镜像。没有后台更新进程。要锁定版本，可在同目录的 `.env` 添加以下两行。

```dotenv
CLIPLAB_IMAGE=ghcr.io/handsomedong/cliplab-web:0.2.4
CLIPLAB_PULL_POLICY=missing
```

首次发布的 GHCR 包默认私有。请在 [GitHub Packages](https://github.com/HandsomeDong/ClipLab/pkgs/container/cliplab-web) 检查可见性。公开包可匿名拉取。私有包需要有读取权限的 GitHub 账号和带 `read:packages` 的个人访问令牌（classic）。让执行部署的 Docker 客户端登录 `ghcr.io`。使用命令行时执行 `docker login ghcr.io -u 你的GitHub用户名`，在密码提示中输入令牌。不要把令牌写进 YAML、`.env`、Git 或聊天。如果 DSM 项目无法使用该登录信息，可选择离线导入。详见 [GitHub 容器仓库说明](https://docs.github.com/en/packages/working-with-a-github-packages-registry/working-with-the-container-registry)。

### 离线导入

1. 在电脑上登录 GitHub，解压 Actions 构建包。包内包含 tar、`docker-compose.yml`、`.env.example`、本说明和 `SHA256SUMS.txt`。在解压目录可运行 `sha256sum -c SHA256SUMS.txt`，Windows 可用 `Get-FileHash -Algorithm SHA256 .\cliplab-web-*.tar` 对照清单。请先校验，再编辑配置。
2. 进入「Container Manager → 映像 → 操作 → 导入 → 从文件添加」。已将文件放进 File Station 时选「从此 DSM」，文件还在电脑上时选「从本地设备」。选择包中的 `cliplab-web-<版本>-<提交前12位>-amd64.tar`。
3. 等映像列表出现 `cliplab-web` 和包内 YAML 对应的完整标签后再创建项目。离线包已配置 `pull_policy: never`，上传文件后仍需导入。无需在映像页单独运行。

### 启动与检查

1. 在「项目 → 创建」中填写项目名 `cliplab`，路径选上面的项目文件夹，使用该文件夹内的 Compose 文件或上传修改后的 YAML。无需再启用 Web Station。确认后启动。
2. 使用手机访问上一节设置的 HTTPS 地址，或内网直连地址，例如 `http://192.168.1.50:9999/`。家庭免登录模式直接进入下载页。仅密码模式首次使用时，需要在 File Station 打开项目的 `data/setup-code.txt`，输入初始化码并设置至少 10 位的访问密码。设置成功后该文件会移除。
3. 在「设置 → 保存方式」选择直接存入素材目录、按平台分类（默认）或按平台和月份分类。以小文件验证任务和实际文件位置。点击任务可查看相对于素材文件夹的路径。Web 端不提供文件浏览、播放、预览或删除素材接口。

已有 Docker CLI 的主机也可在包含上述目录和配置的工作目录执行以下命令。

```sh
# 仅在离线模式下执行下一行，当前目录中只放一个镜像包
docker load -i cliplab-web-*-amd64.tar
docker compose config
docker compose up -d
docker compose ps
```

### 平台登录和共享账号

在「设置 → 平台登录」查看当前标记为「使用中」的方式。每个平台同时只用一个下载账号，手机、电脑和快捷指令共用。测试版只保存在本机，与 NAS 隔离。

- **哔哩哔哩**。点「扫码登录」，用哔哩哔哩 App 扫码并确认。二维码由服务端直接向 B 站申请并在本机生成，无须 Chromium。确认成功后点「保存登录」。超时请点「重新获取二维码」。
- **抖音、快手**。点「扫码登录」。识别到官网二维码时会单独显示。等手机确认，如果官网要求验证，继续在同一窗口内完成。必要时点「打开官网操作」。抖音支持选中官网中的手机号或验证码输入框后使用数字键盘或电脑数字键。按键会传至运行浏览器的主机，仅在本机或可信 HTTPS 连接下使用。请本人操作滑块、发送短信和确认登录。若官网返回扫码页，可选择客户端同步。
- **小红书、TikTok**。优先选择「客户端同步」。需要时在「更多」或「管理」中打开「官网扫码」。若小红书显示 300012，请按平台提示检查网络或反馈。同步不保证另一个网络环境也能登录。
- 官网扫码窗口按需启动。页面放大后用「移动画面」调整位置，再切回「操作网页」。看见登录成功后点「检查登录状态」和「保存登录」。仅有页面跳转不能证明登录有效。请勿分享二维码或登录画面。
- 「更多」或「管理」支持手填 Cookie 和切换登录方式。通过验证的手填、直接扫码或同步结果会替换之前的 Cookie 并立即生效。官网浏览器会话独立保留，可切回或移除。确认失败时不会替换原账号。删除本地记录不会撤销平台授权，必要时请到平台官网管理设备。

### 从 PC 端粘贴 Cookie

两个入口都在「设置 → 平台登录」，复制出的内容是单行文本，无需文件或配对码。

- **单个平台**。PC 端在对应平台旁点「复制 Cookie」。在网页该平台的「更多」或「管理」中粘贴，点「验证并使用」。
- **批量导入**。PC 端点「复制所有 Cookie」，将整行粘贴到网页的批量导入框。核对平台名称后点「一键导入所有 Cookie」。即使只有一个平台有记录，「复制所有 Cookie」也会生成带平台标识的文本。
- **导入结果**。网页逐个平台验证并显示结果，成功后将该 Cookie 设为当前账号，供连接同一服务的设备共用。验证失败或未包含的平台保留原账号。先前的独立官网会话仍可切回。PC 端只复制 ClipLab 当前选择的扫码或手填记录，已过期或无法读取的扫码记录不会自动换成旧的手填值。

剪贴板中是明文登录凭据。只在自己的设备和可信网络上粘贴，使用后清理剪贴板和历史记录。HTTP 不加密传输，建议通过 HTTPS 导入。下方的配对同步功能也可继续使用。

### 从 Windows 客户端同步

1. 使用带「同步到网页」功能的客户端，在「设置 → 平台登录」中登录对应平台。只有通过客户端自身官网登录并加密保存的账号可以同步。手填内容和其他浏览器的账号不会自动传输。
2. 网页端进入「设置 → 平台登录 → 客户端同步」。抖音、快手和 B 站的入口在「更多」或「管理」里。保持窗口打开。本机回环测试直接显示一次性配对码。NAS 上用 File Station 在项目的 `data` 目录打开网页指定的 `cliplab-pair-*.txt`，取得配对码。群晖容器部署时这个码不会通过免登录网页发送。
3. 在桌面客户端所选平台点击「同步到网页」，输入网页显示的内网 IPv4 地址和配对码。核对原生确认框中的平台和地址，再点「授权同步」。只接受本机或内网 IPv4，不跟随重定向。请勿使用他人提供的配对码。
4. 接收端向对应平台验证账号。若官网只返回动态网页，已启用的 browser 服务会在独立临时环境中检查登录，完成后清理该环境。若验证失败请检查网络、账号或官网提示。每次只同步一个平台，5 分钟内有效，使用后即作废。关闭窗口取消配对。不需要设置 ClipLab 访问密码，日常下载也不需要电脑开机。

配对使用一次性密钥和 AES-256-GCM 保护请求与保存回执，存储继续使用独立密钥加密。配对文件仅应允许 NAS 所有者和容器读取。短链接和媒体 CDN 不会收到共享 Cookie。平台登录仍受网络和平台限制，建议通过 HTTPS 访问管理页面。

相同链接可以重复提交，包括在同一批次里多次出现。即使解析到同一作品，每次也独立排队。对成功任务点「重新下载」会新建记录，同名素材自动编号，原文件保持不变。

两个服务使用同一个镜像。browser 没有额外的对外端口，也不挂载素材、数据库或密钥。浏览器配置由 Chromium 存在单独的 Docker 命名卷 `profiles`，按敏感数据保护，升级时保留该卷。手填 Cookie 仍在 ClipLab 数据库中加密保存。免登录模式下所有能访问此页面的设备均能使用、更换或移除共享账号。仅在可信内网使用，推荐 HTTPS。

### 升级与回退

1. 保存旧 YAML，记下旧镜像标签或摘要，保留旧镜像。先确认新版可以拉取或已成功导入，避免停机后才发现网络或权限问题。等队列空闲后停止项目，备份 `data`、`keys` 和浏览器命名卷 `profiles`。
2. 从 0.2.2 至 0.2.4 的旧离线项目切换到 GHCR 时，在原 YAML 的 `cliplab` 和 `browser` 两个服务下分别替换下方两行。若继续离线部署，则将两处 `image` 改为新包 YAML 中的本地镜像名，保留 `pull_policy: never`。使用新模板只需修改顶部的两个锚点。保留项目名称、端口、路径、UID/GID、附加组、认证模式和卷。

   ```yaml
   image: ghcr.io/handsomedong/cliplab-web:latest
   pull_policy: always
   ```

3. 保存后在项目中选择「操作 → 构建」并启动，以后每次想更新 `latest` 时同样操作。使用命令行可在项目目录执行 `docker compose pull` 和 `docker compose up -d`。只重启原容器不会换镜像。检查两个服务状态、`/api/health`、已有下载记录及素材路径。
4. 如需回退，恢复之前的固定版本、镜像摘要或已导入的本地镜像与对应拉取策略，重新构建。若数据库结构不兼容，在服务停止时恢复同一份备份中的数据库和密钥。不要清除项目数据或删除卷。

更早的单容器项目如需官网扫码，请参照新版模板补充 `CLIPLAB_BROWSER: "1"`、`browser` 服务和顶层 `volumes` 声明。

## 4. 手机提交

两部手机共享同一队列。每个输入框处理一条作品，可混合平台批量输入，一次最多 20 条。保留完整分享文案，尤其是小红书链接的参数。在普通 HTTP 页面若“粘贴”按钮不可用，可长按输入框粘贴。浏览器关闭后 NAS 仍会继续执行。

### iPhone 快捷指令

1. 免登录模式直接从下一步开始。密码模式下用 HTTPS 登录 ClipLab，在「设置 → 手机快捷提交」生成提交令牌。令牌仅显示一次，仅有提交权限。请勿分享令牌、写入 URL 或发布含令牌的快捷指令。
2. 在 iPhone 新建快捷指令「下载到 ClipLab」，启用「在共享表单中显示」，接收文本和 URL。可选增加无输入时读取剪贴板的分支。
3. 添加「获取 URL 内容」，地址为你的网页地址加 `/api/tasks/download`。选择 POST。免登录模式添加请求头 `X-ClipLab`，值填 `web`。密码模式添加请求头 `Authorization`，值为 `Bearer <令牌>`，Bearer 后有一个空格。请求体选 JSON，文本字段 `shareUrl` 取快捷指令输入。
4. 读取返回字典的 `message` 字段，显示通知。若得到 `detail`，显示该错误。只有服务确认提交成功后才能关闭快捷指令。个别 App 只提供复制链接时，可用剪贴板方式。

### 安卓

通过受信任的 HTTPS，在支持的 Chrome 中安装网页应用。若系统分享菜单出现 ClipLab，选中后链接会填入输入框，检查并提交。浏览器、机型、局域网域名及来源 App 都会影响是否出现此入口。系统不支持时仍可直接粘贴。分享入口不会在未经确认时自动开始下载。

## 5. 运行与维护

- 默认同时下载 1 个，可调整为 1 至 3 个。连接失败最多额外尝试 2 次。平台限流、拒绝访问或要求登录时，请按平台要求处理。未登录可见范围、账号权限、网络和站点更新会影响结果。Cookie 只用自己的，优先通过 HTTPS 填写，服务端加密保存，网页不会回显。
- 已排队的任务可以取消。重新启动后会恢复队列，未完成的下载会重新解析并从头下载。断电时可能残留隐藏的 `.cliplab-*` 临时目录。手动清理前先停服务并核实目录来源。
- 剩余空间低于预留值时暂停下载。默认预留 5 GiB。每个新文件或图集使用临时目录，成功后再放到最终位置，重名时自动追加编号。文件由容器运行账户创建，电脑需要有相应 SMB 读取权限。
- 清除记录或超过保留天数仅清理历史，**不会删除素材**。历史链接会移除查询参数，只保留 B 站分 P。任务执行所需原链接加密保存，成功或取消后立即解除引用，失败记录保留约一天用于重试。重新下载遇到分享参数过期时，请重新粘贴完整分享文案。
- 更换素材目录时，先让任务结束，停止项目，修改 `x-media-path` 或环境变量，重新部署以重建容器。单纯重启不会替换挂载。已有文件不会自动移动，历史仍保存原来的相对路径。若切换到空目录后需要再次下载，可在成功任务的详情里选择「重新下载」。
- 升级前先停止项目，备份 `data` 和 `keys`，分别妥善保管。新旧版本不要同时访问同一份数据库。导入新映像并修改对应版本标签后重新部署，保留原有目录映射。不要删除项目数据或覆盖 `keys/cliplab.key`。

| 现象 | 排查方法 |
| --- | --- |
| GHCR 报 `denied` 或 `unauthorized` | 检查包的可见性、访问权限和执行部署的 Docker 客户端登录状态。也可使用同次构建的离线包 |
| `No such image: cliplab-web:…` | 核对离线镜像是否已经导入，两个服务的标签都要与 tar 中的本地标签一致，包括提交后缀。保留项目并重新构建 |
| `NanoCPUs can not be set` | 移除旧配置中的 `cpus: 2.0`，保留 `mem_limit: 1g`。选择「仅保存更改」，再到项目中选择「操作 → 构建」。模板已兼容没有启用 CPU CFS 配额的主机 |
| 容器意外停止且「日志」显示「无可用日志」 | 旧配置指定了 `logging: driver: json-file` 时，删除该服务的整个 `logging` 配置块并重新构建，让容器使用 DSM 默认日志驱动。到「容器 → cliplab-cliplab-1 → 日志」查看启动错误 |
| 首次部署时 `data` 为空 | 先确认项目里的 cliplab 容器正在运行。若容器反复重启，查看容器日志中的挂载和权限错误。启动检查通过后会生成 `web.sqlite3`。免登录模式无需 `setup-code.txt` |
| 找不到路径或没有挂载 | 检查盘符对应的 `/volumeN`、目录名称、YAML 及 `./data`、`./keys`。模板禁止自动创建写错的路径 |
| 目录不可写 | `/downloads` 对应素材目录，`/data` 和 `/keys` 对应项目下的同名文件夹。用 File Station 的「属性 → 权限」核对这三个目录。将 `x-user` 设为已获得三处读写权限的专用账户 UID 和 GID。如写入权来自额外的普通群组，可在该服务的 `user` 同级加 `group_add: ["实际群组号"]`。无需启用特权模式或放开所有人权限 |
| 手机打不开 | 检查 YAML 中的监听 IP、端口、防火墙、访客 Wi-Fi 隔离和 DNS。试访问 `/api/health` |
| 网页提示来源不匹配 | 检查 `CLIPLAB_ORIGIN` 与手机实际访问的协议、主机、端口是否一致，直连时可留空 |
| 提交成功但排队不动 | 查看下载页顶部提示，检查磁盘预留值和当前任务数 |
| 密钥不匹配 | 恢复与 `web.sqlite3` 配套的原密钥，请勿重新生成覆盖 |
| 只在某个平台失败 | 确认 NAS 能访问该站点、作品支持保存、完整分享链接和本人登录状态有效 |

## GitHub 自动打包与发布

[工作流](https://github.com/HandsomeDong/ClipLab/actions/workflows/web-docker.yml) 在相关源文件、依赖、部署模板或工作流推送到 `main` 时运行。也可选择 **Run workflow** 手动打包。其他分支的手动构建只提供测试包。

- 构建任务运行 Web 测试，在 Linux AMD64 上构建一次镜像。使用中文路径验证挂载和写入，并检查两种认证模式、健康状态、FFmpeg 和独立浏览器。成功后导出离线包，保留 14 天。
- 主分支发布任务校验离线包、镜像架构和提交标签，再用 GitHub 自动提供的 `GITHUB_TOKEN` 推送同一镜像。无需提供 NAS 地址、账号、Cookie 或 SSH 密钥。只有发布任务申请 `packages: write`。若同名包已经存在，需允许此仓库的 Actions 写入该包。
- `sha-<完整提交 SHA>` 标识构建来源。只有当前 `main` 的成功构建才更新 `latest`。首次发布一个版本时写入对应数字标签，后续同版本构建保留该数字标签。要发布新数字版本，随代码修改 [deploy/VERSION](https://github.com/HandsomeDong/ClipLab/blob/main/deploy/VERSION)，例如将 `0.2.4` 改为 `0.2.5`。桌面版的 `v*` Git 标签仍用于桌面安装包。
- 离线镜像的标签包含提交前 12 位，防止相同版本的多次构建混用。手动下载请在运行详情中核对提交号。若需要长期留存，请在到期前保存离线包。

## 从源码构建

在仓库根目录构建。镜像包含下载后端、静态页面、FFmpeg 和 Chromium。正式运行使用一个 Uvicorn 进程管理队列，另一个服务负责独立浏览器。

```sh
version=$(cat deploy/VERSION)
docker build --platform linux/amd64 -t "cliplab-web:$version" .
docker save -o "cliplab-web-$version-amd64.tar" "cliplab-web:$version"
# 使用在线模板启动本地构建时，在配置好素材路径、用户和端口后执行
CLIPLAB_IMAGE="cliplab-web:$version" CLIPLAB_PULL_POLICY=never docker compose -f deploy/docker-compose.yml up -d
```

本地开发可使用 Node.js 22 及 Python 3.12，在独立虚拟环境安装 `web/requirements.txt` 和 pytest。运行 `npm ci`、`npm run build:web`，将 `backend` 加入 PYTHONPATH，执行 `python -m pytest web/tests` 或 `python -m uvicorn cliplab_backend.web_main:app --host 127.0.0.1 --port 8765 --no-access-log`。本地默认使用仓库下的 `web-data`、`web-keys`、`web-downloads`，可分别通过 `CLIPLAB_APP_DATA`、`CLIPLAB_KEY_DIR`、`CLIPLAB_DOWNLOAD_DIR` 配置。

参考群晖官方的[项目管理说明](https://kb.synology.cn/zh-cn/DSM/help/ContainerManager/docker_project)及[反向代理配置](https://kb.synology.cn/zh-cn/DSM/help/DSM/AdminCenter/system_login_portal_advanced)，另见 [Apple 快捷指令 API 操作](https://support.apple.com/zh-cn/guide/shortcuts/apd58d46713f/ios)和 [Chrome 分享目标说明](https://developer.chrome.com/docs/capabilities/web-apis/web-share-target)。
