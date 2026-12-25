# ClipLab

[中文说明](./README.md)

ClipLab is a local-first video utility for Windows and macOS. Paste share text to download videos in batches or select a region on a local video for watermark removal.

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

- Extracts the real video URL from full share text
- Currently supported platforms: `Douyin`, `Kuaishou`
- Batch download inputs in the desktop app
- Add links individually and use Ctrl / ⌘ + Enter to submit
- “Paste” button to read text directly from the system clipboard
- Uses the post title as the output filename
- Truncates titles after `10` Chinese characters
- Avoids overwriting by auto-renaming duplicate files
- Optional `Douyin Cookie` / `Kuaishou Cookie` fallback in Settings
- Manual watermark-area selection for local videos
- LAN `/remote` page for submitting download tasks from mobile devices
- SQLite-backed task/log persistence with SSE task updates

## Current Scope

- Only single-post downloads for Douyin and Kuaishou are implemented
- QR-code login is not implemented
- Download tries the no-login path first; cookies are only a fallback
- The base build uses the built-in temporal repair algorithm. Optional PyTorch runtimes and model weights are separate.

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

If you also want the fuller STTN runtime:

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
npm run build
npm run package
npm run stop
uv run --project backend --locked --extra dev python -m pytest -q backend/tests
```

## Usage

### Download videos

1. Open the `Download` page in the desktop app
2. Pick an output directory
3. Paste a share text or a direct URL
4. Click `Add` if you want more inputs
5. Click `Paste` if you want to read from the system clipboard
6. Click `Start download` or press Ctrl / ⌘ + Enter
7. Filter tasks by status in the task list. Click a completed task on the home page to open its folder.

Supported input forms include:

- direct URLs
- Douyin share text
- Kuaishou share text
- mixed text containing one valid supported URL

### Cookie fallback

No login is required by default.

If you hit platform restrictions, you can manually fill cookies in `Settings`:

- `Douyin Cookie`
- `Kuaishou Cookie`

Cookies are automatically saved to the local configuration file. Hiding them on screen does not encrypt them. Keep this file private.

### Watermark removal

1. Open the `Watermark Removal` page
2. Pick a local video
3. Drag to select the watermark area
4. Create the watermark-removal task

### Mobile / LAN submission

1. In a packaged build, go to Settings and enable LAN access under Mobile submission.
2. Connect your phone to the same trusted subnet. Open the displayed `http://…:8765/remote` address in the phone browser.
3. Paste the Douyin or Kuaishou share text and submit. The phone shows progress and the file goes to the computer’s download directory.

LAN access is off by default. The app remembers the setting, so switch it off before leaving a trusted network. Other devices on the same subnet can submit downloads while it is on.

## Filename Rules

- The output filename uses the post title first
- Illegal filesystem characters are cleaned automatically
- If the title has `10` or fewer Chinese characters, the full cleaned title is used
- If the title has more than `10` Chinese characters, it is truncated at the 10th Chinese character
- If the title becomes empty, ClipLab falls back to `<platform>_<resolvedId>.mp4`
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

### TypeScript / Electron type check

```bash
npm run lint
```

### Backend tests

```bash
uv run --project backend --locked --extra dev python -m pytest -q backend/tests
```

## Automated builds and releases

The [Desktop packages workflow](.github/workflows/desktop-release.yml) runs on pushes to `main`, manual dispatches, and pushes of `v*` tags. Branch and manual runs only produce test artifacts, retained for seven days. Release tags must match the version in `package.json`, for example `v0.1.0`.

Native Windows x64, macOS arm64, and macOS x64 runners install locked dependencies, run TypeScript checks and Python tests, then build the icons, embedded backend, and desktop packages. Verification starts the backend from the ZIP or DMG with a temporary profile and local port. It processes a test clip with a Chinese filename and checks that both output streams decode.

If a push to `main` passed this workflow on the exact tagged commit and all three artifacts are still available, the release uses those tested packages. Otherwise the tag triggers fresh builds. If GitHub could not assign a Mac runner, retry just that job in Actions.

Only after all three builds pass does the release job use the built-in `GITHUB_TOKEN` with repository write access. It checks the tag and all four files and publishes them with a SHA-256 manifest. Build jobs have read-only repository access.

For example, to prepare the next patch release from `0.1.0`, update the version and push the commit first.

```bash
npm version patch --no-git-tag-version
git add package.json package-lock.json
git commit -m "chore: prepare v0.1.1"
git push origin main
```

When the three builds pass, tag that same commit and push the tag.

```bash
git tag v0.1.1
git push origin v0.1.1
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
- Downloads use system `curl`. Optional models require additional runtime dependencies and weights.
- If audio merging fails after watermark removal, ClipLab keeps the silent video and shows a warning in the task list and logs.

## Verified Download Samples

The current code has already been validated locally with:

- the Douyin sample share text you provided
- the Kuaishou sample share text you provided

Both resolved and downloaded successfully as MP4 files.

## Troubleshooting

### `ffmpeg` not found

- install `ffmpeg`
- or set `CLIPLAB_FFMPEG_PATH`

### Douyin parse failure

- retry once
- if it still fails, fill in a Douyin cookie in Settings and try again

### Port `8765` is occupied

```bash
npm run stop
```

If needed, check whether another non-ClipLab service is using the port.

### `/remote` is not reachable on another device

- enable LAN access in Settings in packaged builds or use `npm run dev:lan` during development
- make sure both devices are on the same network
- make sure your firewall is not blocking port `8765`
