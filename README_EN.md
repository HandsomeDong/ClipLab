# ClipLab

[中文说明](./README.md)

**ClipLab Web for NAS** runs the web UI, download queue and on-demand login browser in a single Linux AMD64 container as of 0.2.5. Run `ghcr.io/handsomedong/cliplab-web:latest` directly, use the [single-service Compose template](./deploy/docker-compose.yml), or download a [tested offline bundle](https://github.com/HandsomeDong/ClipLab/actions/workflows/web-docker.yml). Map host port 9999 to 8765, mount writable folders at `/downloads`, `/data` and `/keys`, and set `PUID` and `PGID`. Reuse the existing `/profiles` volume to keep browser logins across upgrades. See the [Synology Docker guide (Chinese)](./README_DOCKER.md).

ClipLab is a local-first video utility for Windows and macOS. It supports batch downloads of videos and photo posts you have permission to save and lets you select an area of a local video for watermark removal.

> **Project purpose and user responsibilities**
>
> I built ClipLab to explore cross-platform desktop development and video processing. **I share it for learning and technical discussion only, with no intention of making a profit.**
>
> Check that you have the necessary permissions before downloading, editing or sharing content. **You are responsible for any violations of applicable law, platform rules or the rights of others resulting from your use of ClipLab.** See [usage guidelines and rights concerns](#usage-guidelines-and-rights-concerns).

[Download the latest release](https://github.com/HandsomeDong/ClipLab/releases/latest) · [Builds](https://github.com/HandsomeDong/ClipLab/actions/workflows/desktop-release.yml) · [Release guide](#automated-builds-and-releases)

| System | Filename suffix | Installation |
| --- | --- | --- |
| Windows x64 | `Windows-x64-Setup.exe` | Run the installer |
| Windows x64 portable | `Windows-x64.zip` | Extract the entire folder and launch `ClipLab.exe` |
| Mac with Apple silicon | `macOS-arm64.dmg` | Drag ClipLab to Applications |
| Intel Mac | `macOS-x64.dmg` | Drag ClipLab to Applications |

The downloads bundle Python and FFmpeg. Windows builds are unsigned. Mac builds have an ad hoc signature without Apple notarization. The OS may display a warning about the developer. Download from the project release page and check the file against the accompanying `SHA256SUMS.txt`.

## Preview

![ClipLab Preview](./docs/images/app-preview.png)

## Features

- Extract a single post link from share text and mix platforms in a batch
- Download videos from Douyin, Kuaishou, Xiaohongshu (RedNote), Bilibili and TikTok
- Save ordered photo posts from Douyin, Kuaishou, Xiaohongshu and TikTok with accompanying audio when available
- Add links individually and use Ctrl / ⌘ + Enter to submit
- “Paste” button to read text directly from the system clipboard
- Uses the post title as the output filename
- Truncates titles after `10` Chinese characters
- Avoids overwriting by auto-renaming duplicate files
- Official-site QR sign-in or manual cookies for each of the five platforms
- Local text and small logo repair, plus AI subtitle removal on Windows x64
- LAN `/remote` page for submitting download tasks from mobile devices
- SQLite-backed task/log persistence with SSE task updates

## Current Scope

- Each input uses the first supported link. Profile archives, playlists, live streams and paid or protected content are outside the current scope.
- The site must make the media available to the current visitor. Regional access, account status, permissions and website changes can affect availability.
- Saved sessions are for desktop downloads. Post visibility restrictions still apply after sign-in.
- Windows x64 packages include STTN and ONNX Runtime. Motion-compensated repair is built into both Windows and macOS packages.

## Usage guidelines and rights concerns

- **Follow platform rules.** Comply with applicable laws and the terms of [Douyin](https://www.douyin.com/draft/douyin_agreement/douyin_agreement_user.html?id=6773906068725565448) and [Kuaishou](https://www.kuaishou.com/about/policy?tab=protocol). Check that the platform permits your method of access and download. Do not automate content collection without permission.
- **Protect system security.** Do not bypass authentication, access controls or download restrictions. Never gain unauthorized access to, take control of or damage someone else's computer systems. Stop sending requests if the platform denies access or applies a rate limit. Do not disrupt the service with excessive requests or repeated retries.
- **Protect accounts and data.** Use only your own account and credentials. Do not obtain, use or disclose anyone else's cookies, personal information or nonpublic data without authorization.
- **Respect creators.** Even when videos are public, download and process only your own work or content you have permission to use. Obtain permission before removing someone else's watermark, attribution or copyright notice, or reposting or reselling their work.
- **Keep use noncommercial.** Please do not use ClipLab to offer paid services such as extracting video links or downloading videos for others.

If you are a rights holder and believe this project infringes your rights, please share a public link and a short description through [GitHub Issues](https://github.com/HandsomeDong/ClipLab/issues) so I can investigate. Issues are public. Keep cookies, sign-in QR codes, identity documents and other sensitive information private.

## Tech Stack

- Desktop: `Electron`, `React 18`, `TypeScript`, `Vite`
- Backend: `Python 3.12`, `FastAPI`
- Tooling: `uv`, `ffmpeg`, `curl`
- Storage: `SQLite`

## Development Requirements

- `Node.js 22+`
- `Python 3.12+`
- `uv`
- `ffmpeg`
- `curl`

Recommended on macOS via Homebrew:

```bash
brew install node@22 python@3.12 uv ffmpeg curl
```

If you want `npm run dev:clean` to automatically reclaim old listeners, make sure `lsof` is available. On macOS it usually already is.

## Quick Start

### 1. Install frontend dependencies

```bash
npm ci
```

### 2. Install backend dependencies

```bash
uv sync --project backend --locked --python 3.12 --extra dev
```

Windows x64 packaging prepares STTN automatically. To use the same inference engine in development, run this once from the repository root.

```bash
uv run --no-project --python 3.12 --with onnx==1.24.0 --with numpy==2.3.5 scripts/prepare-sttn.py
```

The converter verifies the SHA-256 of the [pinned VSR checkpoint](https://github.com/YaoFANGUK/video-subtitle-remover/tree/66241f64c1be5ea6673bb33d10862324258e97ad) and the resulting ONNX graph. It writes only to `backend/build/sttn/`, which is ignored by Git. For offline builds, point `CLIPLAB_STTN_CHECKPOINT` to the matching `infer_model.pth`. See the [conversion notes](scripts/licenses/VSR-NOTICE.md) and [license](scripts/licenses/VSR-LICENSE.md).

Developers with separate PyTorch weights can install the optional dependencies.

```bash
uv sync --project backend --extra dev --extra sttn
```

### 3. Start the desktop app in development mode

```bash
npm run dev
```

This starts:

- renderer build watch
- local FastAPI backend
- Electron compile watch
- Electron desktop app

### 4. Start in LAN mode

Development LAN mode exposes the full backend on all interfaces. Use it only on a trusted development network. For normal use, enable mobile submission in the packaged app instead.

```bash
npm run dev:lan
```

### 5. Clean up stale dev processes

```bash
npm run stop
```

## Common Commands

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

## Usage

### Download videos and photo posts

1. Open the `Download` page in the desktop app
2. Pick an output directory
3. Paste a share text or a direct URL
4. Click `Add` if you want more inputs
5. Click `Paste` if you want to read from the system clipboard
6. Click `Start download` or press Ctrl / ⌘ + Enter
7. Filter tasks by status in the task list. Click a completed task on the home page to open its folder.

Paste a direct URL, short link or full share message. Keep the entire URL for Xiaohongshu notes. New task records omit URL queries and fragments except for Bilibili's part number.

| Platform | Supported inputs | Output |
| --- | --- | --- |
| Douyin, Kuaishou, Xiaohongshu, TikTok | Individual videos and photo posts | MP4 for videos or one folder of numbered images per post |
| Bilibili | BV or av video links and equivalent short URLs | Use `?p=2` to select a part. Bundled FFmpeg remuxes separate video and audio tracks into one MP4 without re-encoding |

Images retain their original order and detected formats, such as `001.jpg` and `002.webp`. An accompanying track, when supplied, is saved separately as `audio.m4a`, `audio.mp3` or another matching format. Posts without audio simply contain pictures. If an optional track fails, ClipLab keeps the photos and shows a warning. A missing photo fails the task. Click a completed photo task to open its folder.

### Platform sign-in

You can skip this step for posts you have permission to download without signing in. Open **Settings → Platform sign-in (平台登录)** to manage each platform separately. Choose **手填 Cookie** to expand the manual entry field.

1. Select **扫码登录** next to the platform, scan the official QR code with the matching mobile app and follow any verification prompts. If a code does not appear immediately, choose **登录** and select QR sign-in.
2. The window closes when a session is detected. **已自动填写** indicates a saved session. If the window stays open, select **检测登录**. Cancelling or reaching the five-minute timeout preserves the previous settings.
3. **重新扫码** updates the session. **切换手填 → 移除并切换** deletes the local sign-in record and restores the previous manual cookie. Clear the manual field to use anonymous mode.

![Example sign-in settings with simulated data](./docs/images/platform-login.png)

Each sign-in uses an isolated, temporary window. ClipLab saves the session under `logins/` in your application data directory using OS-backed encryption. It does not import cookies from other browsers. **Manually entered cookies are still saved in plain text** in `config.json`. The eye button only controls visibility. Keep your application data private. The installer and portable build share the same user profile.

In **平台登录**, use **复制 Cookie** for the active cookie header of one platform or **复制所有 Cookie** for a single line containing all available ClipLab accounts. Paste it into [ClipLab Web](README_DOCKER.md#从-pc-端粘贴-cookie) under **设置 → 平台登录**. Copying does not create a file or send anything. This plain text contains sign-in credentials. Clear the clipboard and its history after use.

Desktop downloads send login data only to a loopback backend. The resolver and downloader scope cookies to the matching platform's HTTPS hosts and recheck redirects. Mobile submissions do not inherit desktop credentials. The platform controls sign-in options, additional verification and post visibility. Sign in again if the platform revokes your session early.

### Subtitle and watermark removal

Choose a local video you own or have permission to edit. Drag over the area in the preview. ClipLab keeps the original and adds `_no_watermark` to the output name.

- **AI subtitle removal** uses STTN to repair burned-in text. Windows x64 packages include the model. Select the bottom of the frame with one click or draw a box around the longest line and its outline. Detection skips frames without subtitles. Turn it off to process the entire box on every frame if unusual fonts or low contrast cause missed text.
- **Text watermark** targets the strokes of small labels and uses aligned frames from the same shot when possible.
- **Whole region** works best for small solid logos. A large selection can look blurry.

Processing runs locally. Windows uses DirectML for inference and NVENC for encoding when available. CPU inference can take significantly longer. The task list reports the engine, processed frame count and elapsed time. Fast motion, complex textures and long occlusions may still produce visible artifacts.

### Mobile / LAN submission

1. In a packaged build, go to Settings and enable LAN access under Mobile submission.
2. Connect your phone to the same trusted subnet. Open the displayed `http://…:8765/remote` address in the phone browser.
3. Paste a supported link or share message and submit. The phone shows progress and your video or photo folder goes to the computer’s download directory.

LAN access is off by default. The app remembers the setting, so switch it off before leaving a trusted network. Other devices on the same subnet can submit downloads while it is on.

## Filename Rules

- Videos and photo folders use the post title when available
- Illegal filesystem characters are cleaned automatically
- File stems are limited to 180 UTF-8 bytes and adjusted for reserved system names
- If the title has more than `10` Chinese characters, it is truncated at the 10th Chinese character
- If the title is empty, ClipLab falls back to the platform name and post ID
- Duplicate names are auto-renamed with suffixes like ` (2)`, ` (3)`, and so on

## Project Structure

```text
ClipLab/
├─ electron/                    # Electron main process and preload
├─ src/                         # React renderer and shared types
├─ backend/
│  ├─ cliplab_backend/
│  │  ├─ services/              # resolvers, downloaders, task/model/watermark logic
│  │  ├─ storage/               # SQLite persistence
│  │  └─ main.py                # FastAPI entrypoint
│  └─ tests/                    # backend tests
├─ scripts/                     # development helper scripts
├─ docs/                        # README preview assets and documentation resources
├─ app-data/                    # runtime data directory (ignored)
└─ tmp/                         # local reference projects (ignored)
```

## Icon Location

Place your app icon here:

- `public/assets/icons/app-icon.png`

The app now uses that file for:

- the top-left brand icon
- the Electron window icon
- the macOS Dock icon

Packaging scripts now generate the platform icons from this PNG automatically:

- `.icns` for macOS
- `.ico` for Windows

So `app-icon.png` is the only icon file you need to maintain manually.

## Environment Variables

Supported backend environment variables:

- `CLIPLAB_APP_DATA`
- `CLIPLAB_BACKEND_URL`
- `CLIPLAB_FFMPEG_PATH`
- `CLIPLAB_STTN_AUTO_MODEL_URL`
- `CLIPLAB_LAMA_MODEL_URL`
- `CLIPLAB_PID_FILE`

Development uses the project’s `app-data/` directory by default. Packaged builds use Electron’s user data directory. Runtime data includes

- `cliplab.sqlite3`
- `logs/`
- `models/`
- default output directory `ClipLab/`

## Validation

### TypeScript checks and desktop sign-in tests

```bash
npm run lint
npm run test:desktop
```

### Backend tests

```bash
uv run --project backend --locked --extra dev python -m pytest -q backend/tests
```

## Automated builds and releases

### Web image

[ClipLab Web AMD64](.github/workflows/web-docker.yml) builds and tests the image on relevant pushes to `main` and on manual runs. The offline artifact includes the tested image, matching Compose file, configuration example and checksums. It expires after 14 days. The main branch publishes the same image to GHCR. Use `latest` for updates, `sha-<full commit SHA>` for a specific build or the first published build of a version from [deploy/VERSION](deploy/VERSION). If the package is private, sign in to GHCR with a read-only package token. Updating the NAS is a separate manual step.

### Desktop packages

The [Desktop packages workflow](.github/workflows/desktop-release.yml) runs on pushes to `main`, manual dispatches, and pushes of `v*` tags. Branch and manual runs only produce test artifacts, retained for seven days. Release tags must match the version in `package.json`, for example `v0.2.0`.

Native Windows x64, macOS arm64, and macOS x64 runners install locked dependencies, run TypeScript checks, desktop sign-in tests and Python tests, then build the icons, embedded backend, and desktop packages. Verification starts the backend from the ZIP or DMG with a temporary profile and local port. It processes a test clip with a Chinese filename and checks that both output streams decode.

If a push to `main` passed this workflow on the exact tagged commit and all three artifacts are still available, the release uses those tested packages. Otherwise the tag triggers fresh builds. If GitHub could not assign a Mac runner, retry just that job in Actions.

Only after all three builds pass does the release job use the built-in `GITHUB_TOKEN` with repository write access. It checks the tag and all four files and publishes them with a SHA-256 manifest. Build jobs have read-only repository access.

For example, to upgrade from `0.1.2` to `0.2.0`, set the version in `backend/pyproject.toml` and `backend/cliplab_backend/__init__.py` to `0.2.0`, then update the desktop version and lockfiles and push the commit.

```bash
npm version 0.2.0 --no-git-tag-version
uv lock --project backend
git add package.json package-lock.json backend/pyproject.toml backend/cliplab_backend/__init__.py backend/uv.lock
git commit -m "chore: prepare v0.2.0"
git push origin main
```

When the three builds pass, tag that same commit and push the tag.

```bash
git tag v0.2.0
git push origin v0.2.0
```

Retry transient failures in Actions. If changes are needed after publication, use a new version and keep existing tags and releases intact.

## Local packaging

After setting up the development dependencies, build on the target OS and CPU architecture. The scripts prepare icons, compile the renderer and Electron code, freeze the backend with PyInstaller and run electron-builder. A first build requires internet access.

| Command | Outputs in `release/` |
| --- | --- |
| `npm run package:win` | NSIS installer, portable ZIP, and `win-unpacked/` |
| `npm run package:mac` | DMG for the host architecture |
| `npm run package` | Selects the host platform |

Verify a Windows x64 portable package with the following command. For ad hoc Mac builds, set `CSC_IDENTITY_AUTO_DISCOVERY=false` before packaging and use `arm64` or `x64` as appropriate for verification.

```bash
uv run --project backend --locked python scripts/verify-package.py x64
```

- Use a square PNG at `public/assets/icons/app-icon.png`. A size of at least 1024 × 1024 is recommended.
- Downloads use system `curl`. Windows x64 packages support offline AI subtitle removal. Extra PyTorch models require separate setup.
- If audio merging fails after watermark removal, ClipLab keeps the silent video and shows a warning in the task list and logs.

## Troubleshooting

### `ffmpeg` not found

- install `ffmpeg`
- or set `CLIPLAB_FFMPEG_PATH`

### Cannot resolve a post

- Stop sending requests if the site denies access, applies a rate limit or restricts the post's visibility. If the network connection dropped, retry once it is restored.
- If the site allows the download but requires sign-in, scan the QR code or enter the cookie from your own account in Settings.
- Keep the full link, particularly the query string for a Xiaohongshu note. Use a single Bilibili video or part URL.

### Port `8765` is occupied

```bash
npm run stop
```

If needed, check whether another non-ClipLab service is using the port.

### `/remote` is not reachable on another device

- enable LAN access in Settings in packaged builds or use `npm run dev:lan` during development
- make sure both devices are on the same network
- make sure your firewall is not blocking port `8765`
