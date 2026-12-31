# ClipLab Web · 群晖 Docker 部署

从 0.2.5 起，**一个镜像、一个容器、一个网页端口**就能使用下载队列、扫码浏览器和 Cookie 导入。适用于安装了 Container Manager 的群晖 DS225+ 及其他 Linux AMD64 主机。手机提交后由 NAS 下载，电脑可关机。仅保存有权下载且平台允许保存的作品。

- **第一次安装**可以在[映像直接运行](#映像直接运行)中填几项，无需 YAML。
- 习惯命令行可用 [docker run](#docker-run)。需要用项目管理配置时可选 [Compose](#compose-项目)。
- **已有 0.2.2 至 0.2.4** 请先看[升级与回退](#升级与回退)，尤其要保留已有的浏览器卷。不要启动两个实例共用一份数据库。

## 1. 先准备三个文件夹

在 File Station 里新建 `data` 和 `keys`，素材可选已有文件夹。三个目录相互独立。示例中的存储空间号、共享文件夹名均可更换。

| 群晖文件夹示例 | 容器内路径（固定） | 内容 |
|---|---|---|
| `/volume1/创作/视频素材` | `/downloads` | 下载的素材 |
| `/volume1/docker/cliplab/data` | `/data` | 数据库、队列、设置、加密的 Cookie |
| `/volume1/docker/cliplab/keys` | `/keys` | 与数据库配套的密钥 |

三处都要选**读写**，运行用户还要有父目录穿越权限。选一个能在这三处创建、重命名、删除临时文件的普通账户。可在 DSM 任务计划中以该用户运行一次 `id`，或在已有终端执行 `id 用户名`。例如 `uid=1032(...) gid=100(...)` 对应 `PUID=1032`、`PGID=100`。素材文件夹名称支持中文和空格。不要映射整个共享盘，不要把数据库和密钥放到素材文件夹或电脑挂载的 SMB 盘上。

## 2. 选择一种运行方式

### 映像直接运行

1. 在 **NAS 的 Docker** 中拉取 `ghcr.io/handsomedong/cliplab-web:0.2.5`，或用 `latest`。镜像位于 GitHub Container Registry，默认的 Docker Hub 搜索可能找不到。若已拉取或已从离线包导入，直接做下一步。
2. 打开「Container Manager → 映像」，选中 ClipLab，点「运行」。容器名可填 `cliplab`，勾选自动重新启动。保持默认启动命令和桥接网络，无需启用特权模式、Web Station 或另建浏览器容器。
3. 端口只映射一条 TCP，本地端口填 `9999`，容器端口填 `8765`。本地端口被占用时只改左边。存储空间按上表添加三个文件夹。**新装时让 Docker 自动管理 `/profiles` 卷**，不用再建文件夹。
4. 在「环境」里修改下表的值。完成后启动，按[启动检查](#启动检查)验证。

| 环境变量 | 怎么填 |
|---|---|
| `PUID`、`PGID` | 分两项填写上一步查到的数字，默认均为 `10001`，禁止填 `0` |
| `CLIPLAB_EXTRA_GID` | 仅当写入权来自附加组时填写该组的数字 GID，优先选普通组 |
| `CLIPLAB_AUTH` | 默认 `password`。仅可信家庭内网可填 `none` 直接进入下载页 |
| `TZ` | 默认 `Asia/Shanghai` |
| `CLIPLAB_ORIGIN` | 手机直连留空，反向代理见下文 |

容器启动器负责切换用户及转发停止信号，不会批量修改 NAS 文件的所有者或权限。网页和浏览器进程均以非 root 身份运行，附加组仅传给网页下载进程。浏览器服务在容器内监听 `127.0.0.1:8766`，Chromium 按需启动。**不要映射 8766**。

### docker run

下面的命令在 NAS 终端执行。把地址、账户 ID 和三个目录换成实际值。已拉取镜像可以省略第一行。通过 `-v cliplab_profiles:/profiles` 固定浏览器卷名称，以后重建更容易复用。

```sh
docker pull ghcr.io/handsomedong/cliplab-web:0.2.5
docker run -d --name cliplab --restart unless-stopped --stop-timeout 75 \
  -p 192.168.1.50:9999:8765 \
  -e PUID=1032 -e PGID=100 \
  -v "/volume1/创作/视频素材:/downloads" \
  -v "/volume1/docker/cliplab/data:/data" \
  -v "/volume1/docker/cliplab/keys:/keys" \
  -v cliplab_profiles:/profiles \
  ghcr.io/handsomedong/cliplab-web:0.2.5
```

只在可信内网免登录时，在镜像名之前增加 `-e CLIPLAB_AUTH=none`。默认的 `password` 模式会生成初始化码。

### Compose 项目

把[在线模板](./deploy/docker-compose.yml)放在与 `data`、`keys` 同级的项目文件夹中。修改顶部四项，保留锚点名。命令行和 YAML 中的 NAS 路径需要完整的 `/volumeN/...`，可在 File Station 属性里查看。

```yaml
x-media-path: &media-path "/volume1/创作/视频素材"
x-puid: &puid "1032"
x-pgid: &pgid "100"
x-web-port: &web-port "192.168.1.50:9999:8765"
```

也可保留 YAML，复制 [.env.example](./deploy/.env.example) 为同目录的 `.env` 并填写 `CLIPLAB_MEDIA_PATH`、`PUID`、`PGID`、`CLIPLAB_BIND_IP` 和 `CLIPLAB_PORT`。YAML 字面量中的美元符号写作两个美元符号。默认 `127.0.0.1` 留给 NAS 本机反向代理，手机直连改成群晖的实际内网 IP。

在「Container Manager → 项目 → 创建」填名称 `cliplab`，选项目文件夹和现有 YAML，跳过 Web Station 并启动。也可在项目目录执行 `docker compose config` 和 `docker compose up -d`。在线模板在部署时拉取 `latest`，没有后台更新进程。要固定版本，在 `.env` 添加以下两行。

```dotenv
CLIPLAB_IMAGE=ghcr.io/handsomedong/cliplab-web:0.2.5
CLIPLAB_PULL_POLICY=missing
```

### 离线导入

在电脑上登录 GitHub，从 [ClipLab Web AMD64](https://github.com/HandsomeDong/ClipLab/actions/workflows/web-docker.yml) 成功运行页面下载 `ClipLab-Web-…-amd64` 并解压。包内包含 tar、`docker-compose.yml`、`.env.example`、本说明和 `SHA256SUMS.txt`。可用 `sha256sum -c SHA256SUMS.txt` 或 Windows 的 `Get-FileHash -Algorithm SHA256 .\cliplab-web-*.tar` 校验。

在「Container Manager → 映像 → 操作 → 导入 → 从文件添加」选择 tar。等列表中出现完整的本地标签后，选中它按[映像直接运行](#映像直接运行)操作，或者使用离线包附带的单服务 YAML 建项目。离线模板的本地标签含提交后缀，保留其 `pull_policy: never`。只做其中一种即可。

### 启动检查

- 只应有一个新容器，检查 `http://群晖内网IP:9999/api/health` 返回 `{"status":"ok"}`，其中包含内置浏览器服务的就绪检查。
- 在同一家庭网络的手机上打开 `http://群晖内网IP:9999/`。密码模式首次使用时，从 `data/setup-code.txt` 取初始化码，设置至少 10 位的访问密码。免登录模式无需该文件。
- 确认生成 `data/web.sqlite3` 和 `keys/cliplab.key`。进入「设置 → 保存方式」，可选直接保存、按平台（默认）或按平台和月份分类。用小文件验证实际保存位置。任务详情显示相对路径，网页不提供素材播放、预览或删除功能。

## 3. 内网访问与账号

端口仅允许可信家庭网段访问，不设置路由器端口转发。HTTP 直连会明文传输请求和登录凭据，建议通过 HTTPS 导入账号。访问免登录网页的设备可以提交任务、查看记录、使用和修改共享账号。

### 使用 DSM 内网 HTTPS（推荐）

使用 Compose 或 docker run 时保留 `127.0.0.1:9999:8765`，在 DSM「控制面板 → 登录门户 → 高级 → 反向代理服务器」中，将你自己的内网 HTTPS 域名转发到 `http://127.0.0.1:9999`，配置手机信任的证书和仅允许家庭网段的访问规则。让手机在内网能解析此域名。在 YAML 的 environment 内把 `CLIPLAB_ORIGIN` 设为浏览器实际访问的 HTTPS 来源，例如 `"https://clip.example.com"`。包括非默认端口，不带路径。配置后用相同地址打开网页。不要将仅绑定地址当作唯一访问控制。

### 家庭内网免登录

在 `services.cliplab.environment` 下将 `CLIPLAB_AUTH` 设置为 `"none"`，或在通用模板同目录的 `.env` 写入 `CLIPLAB_AUTH=none`。保存配置并重新构建项目后，直接打开下载页即可。手机无需初始化码、访问密码或登录 Cookie。需要平台登录的作品可到「设置 → 平台登录」扫码，也可手填 Cookie。

所有能访问该端口的设备都能查看任务、发起下载和修改设置。仅在受信任的家庭内网启用，避免公开转发端口。免登录会移除上次未使用的初始化码，保留已有密码、平台配置、素材和任务。通用模板默认使用 `password`，切回此模式后，已有密码继续有效，未设置密码的安装会生成新的初始化码。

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
4. 接收端向对应平台验证账号。若官网只返回动态网页，内置浏览器会在独立临时环境中检查登录，完成后清理该环境。若验证失败请检查网络、账号或官网提示。每次只同步一个平台，5 分钟内有效，使用后即作废。关闭窗口取消配对。不需要设置 ClipLab 访问密码，日常下载也不需要电脑开机。

配对使用一次性密钥和 AES-256-GCM 保护请求与保存回执，存储继续使用独立密钥加密。配对文件仅应允许 NAS 所有者和容器读取。短链接和媒体 CDN 不会收到共享 Cookie。平台登录仍受网络和平台限制，建议通过 HTTPS 访问管理页面。

相同链接可以重复提交，包括在同一批次里多次出现。即使解析到同一作品，每次也独立排队。对成功任务点「重新下载」会新建记录，同名素材自动编号，原文件保持不变。

### 升级与回退

1. 等任务结束，记录旧镜像、端口、挂载、用户及认证设置。在旧项目或容器中**停止**服务，保留旧环境并备份 `data`、`keys` 和 `/profiles` 对应的卷。不要清除项目、删除卷、覆盖密钥，也不要让两个实例同时读写同一数据库。
2. **旧双容器项目**可直接在原项目换成新版[单服务 YAML](./deploy/docker-compose.yml)，沿用项目名和 `profiles:/profiles`。保留原来的素材路径、`data`、`keys`、端口和认证模式。旧 `user` 或 `CLIPLAB_USER=1032:100` 拆成 `PUID=1032`、`PGID=100`，已有附加组可填 `CLIPLAB_EXTRA_GID`。移除旧的 `browser` 服务，不要沿用旧的 `user:`、`init:` 或浏览器启动命令。只在原 YAML 换镜像会保留旧架构。
3. **改用直接运行**时，继续挂载原来的三个目录。如果要保留官网浏览器登录，请核对原 `browser` 容器挂载到 `/profiles` 的实际卷名，在 `docker run` 中用 `-v 原卷名:/profiles` 复用它。群晖界面无法选择旧卷时，可改用上一步的同名项目。选择全新浏览器卷后，官网扫码账号需重新登录，PC 导入的 Cookie、下载记录和设置仍随原数据库与密钥保留。
4. **后续更新**时，直接运行的容器要复用上述挂载和环境变量。Docker 新建容器不会自动认领旧匿名卷，详见 [Docker 卷说明](https://docs.docker.com/engine/storage/volumes/#named-and-anonymous-volumes)。Compose 项目则选择「操作 → 构建」并启动，或执行 `docker compose pull` 和 `docker compose up -d`。仅重启已有容器不会更新镜像。
5. 检查网页、历史记录、共享登录和素材写入，确认正常再处理停用的旧容器。需要回退时先停新版，再按旧配置和旧镜像启动，必要时从同一份备份恢复数据、密钥和卷。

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
| `No such image: cliplab-web:…` | 核对离线镜像是否已经导入，使用的标签要与 tar 中的本地标签一致，包括提交后缀。保留项目并重新构建 |
| `/profiles` 不可写 | 新装时让 Docker 自动管理该卷。升级时检查旧命名卷是否正确，保留原权限。不要为新容器随意绑定一个空的普通共享文件夹到 `/profiles` |
| `NanoCPUs can not be set` | 移除旧配置中的 `cpus: 2.0`，保留 `mem_limit: 1g`。选择「仅保存更改」，再到项目中选择「操作 → 构建」。模板已兼容没有启用 CPU CFS 配额的主机 |
| 容器意外停止且「日志」显示「无可用日志」 | 旧配置指定了 `logging: driver: json-file` 时，删除该服务的整个 `logging` 配置块并重新构建，让容器使用 DSM 默认日志驱动。到「容器 → cliplab-cliplab-1 → 日志」查看启动错误 |
| 首次部署时 `data` 为空 | 先确认项目里的 cliplab 容器正在运行。若容器反复重启，查看容器日志中的挂载和权限错误。启动检查通过后会生成 `web.sqlite3`。免登录模式无需 `setup-code.txt` |
| 找不到路径或没有挂载 | 检查盘符对应的 `/volumeN`、目录名称、YAML 及 `./data`、`./keys`。模板禁止自动创建写错的路径 |
| 目录不可写 | `/downloads` 对应素材目录，`/data` 和 `/keys` 对应项目下的同名文件夹。用 File Station 的「属性 → 权限」核对这三个目录。将 `PUID`、`PGID` 设为已获得三处读写权限的账户和组编号。写入权来自附加组时设置 `CLIPLAB_EXTRA_GID`。无需启用特权模式或放开所有人权限 |
| 手机打不开 | 检查 YAML 中的监听 IP、端口、防火墙、访客 Wi-Fi 隔离和 DNS。试访问 `/api/health` |
| 网页提示来源不匹配 | 检查 `CLIPLAB_ORIGIN` 与手机实际访问的协议、主机、端口是否一致，直连时可留空 |
| 提交成功但排队不动 | 查看下载页顶部提示，检查磁盘预留值和当前任务数 |
| 密钥不匹配 | 恢复与 `web.sqlite3` 配套的原密钥，请勿重新生成覆盖 |
| 只在某个平台失败 | 确认 NAS 能访问该站点、作品支持保存、完整分享链接和本人登录状态有效 |

## GitHub 自动打包与发布

[工作流](https://github.com/HandsomeDong/ClipLab/actions/workflows/web-docker.yml) 在相关源文件、依赖、部署模板或工作流推送到 `main` 时运行。也可选择 **Run workflow** 手动打包。其他分支的手动构建只提供测试包。

- 构建任务运行 Web 测试，在 Linux AMD64 上构建一次镜像。用普通 docker run 和单服务 Compose 分别检查中文挂载路径、两种认证模式、进程权限、健康状态、FFmpeg、Chromium 和旧登录卷。成功后导出离线包，保留 14 天。
- 主分支发布任务校验离线包、镜像架构和提交标签，再用 GitHub 自动提供的 `GITHUB_TOKEN` 推送同一镜像。无需提供 NAS 地址、账号、Cookie 或 SSH 密钥。只有发布任务申请 `packages: write`。若同名包已经存在，需允许此仓库的 Actions 写入该包。
- `sha-<完整提交 SHA>` 标识构建来源。只有当前 `main` 的成功构建才更新 `latest`。首次发布一个版本时写入对应数字标签，后续同版本构建保留该数字标签。要发布新数字版本，随代码修改 [deploy/VERSION](https://github.com/HandsomeDong/ClipLab/blob/main/deploy/VERSION)，例如将 `0.2.5` 改为 `0.2.6`。桌面版的 `v*` Git 标签仍用于桌面安装包。
- 离线镜像的标签包含提交前 12 位，防止相同版本的多次构建混用。手动下载请在运行详情中核对提交号。若需要长期留存，请在到期前保存离线包。

## 从源码构建

在仓库根目录构建。镜像包含下载后端、静态页面、FFmpeg 和 Chromium。正式运行使用一个 Uvicorn 进程管理队列，同一容器的另一进程负责内置浏览器。

```sh
version=$(cat deploy/VERSION)
docker build --platform linux/amd64 -t "cliplab-web:$version" .
docker save -o "cliplab-web-$version-amd64.tar" "cliplab-web:$version"
# 使用在线模板启动本地构建时，在配置好素材路径、用户和端口后执行
CLIPLAB_IMAGE="cliplab-web:$version" CLIPLAB_PULL_POLICY=never docker compose -f deploy/docker-compose.yml up -d
```

本地开发可使用 Node.js 22 及 Python 3.12，在独立虚拟环境安装 `web/requirements.txt` 和 pytest。运行 `npm ci`、`npm run build:web`，将 `backend` 加入 PYTHONPATH，执行 `python -m pytest web/tests` 或 `python -m uvicorn cliplab_backend.web_main:app --host 127.0.0.1 --port 8765 --no-access-log`。本地默认使用仓库下的 `web-data`、`web-keys`、`web-downloads`，可分别通过 `CLIPLAB_APP_DATA`、`CLIPLAB_KEY_DIR`、`CLIPLAB_DOWNLOAD_DIR` 配置。

参考群晖官方的[项目管理说明](https://kb.synology.cn/zh-cn/DSM/help/ContainerManager/docker_project)及[反向代理配置](https://kb.synology.cn/zh-cn/DSM/help/DSM/AdminCenter/system_login_portal_advanced)，另见 [Apple 快捷指令 API 操作](https://support.apple.com/zh-cn/guide/shortcuts/apd58d46713f/ios)和 [Chrome 分享目标说明](https://developer.chrome.com/docs/capabilities/web-apis/web-share-target)。
