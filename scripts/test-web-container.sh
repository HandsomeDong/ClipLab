#!/usr/bin/env bash
# Exercise a fresh GUI-style run and a Compose upgrade using only disposable data.
set -euo pipefail
image=${CLIPLAB_IMAGE:?Set CLIPLAB_IMAGE to the local test image}
tmp=$(mktemp -d)
export COMPOSE_PROJECT_NAME="cliplabtest-$$"
export CLIPLAB_MEDIA_PATH="$tmp/视频 素材" PUID="$(id -u)" PGID="$(id -g)"
direct="$COMPOSE_PROJECT_NAME-direct"
profiles="${COMPOSE_PROJECT_NAME}_profiles"
mkdir -m 700 "$CLIPLAB_MEDIA_PATH" "$tmp/data" "$tmp/keys"
cp deploy/docker-compose.yml "$tmp/"
compose() { docker compose -f "$tmp/docker-compose.yml" "$@"; }
cleanup() {
  if [ "$?" != 0 ]; then
    docker logs "$direct" 2>&1 | tail -40 || true
    compose logs --tail=40 || true
  fi
  docker rm -fv "$direct" >/dev/null 2>&1 || true
  compose down -v || true
}
trap cleanup EXIT
unset CLIPLAB_IMAGE CLIPLAB_PULL_POLICY
compose config --format json | jq -e '
  (.services | keys == ["cliplab"]) and
  .services.cliplab.image == "ghcr.io/handsomedong/cliplab-web:latest" and
  .services.cliplab.pull_policy == "always"'
export CLIPLAB_IMAGE="$image" CLIPLAB_PULL_POLICY=never
test "$(docker image inspect --format '{{json .Config.ExposedPorts}}' "$image" | jq -r 'keys[]')" = '8765/tcp'

# Same three bind mounts as Container Manager "Run". No extra services or commands.
docker run -d --name "$direct" -p 127.0.0.1:9999:8765 \
  -v "$CLIPLAB_MEDIA_PATH:/downloads" -v "$tmp/data:/data" -v "$tmp/keys:/keys" \
  -e PUID -e PGID -e CLIPLAB_EXTRA_GID=101 -e CLIPLAB_AUTH=none "$image"
api=http://127.0.0.1:9999
for i in {1..60}; do
  if curl -fs "$api/api/health" >/dev/null; then break; fi
  test "$(docker inspect --format '{{.State.Running}}' "$direct")" = true
  sleep 1
done
curl -fsS "$api/api/health" | jq -e '.status == "ok"'
curl -fsS "$api/" | grep ClipLab
curl -fsS "$api/api/session" | jq -e '.passwordless == true'
curl -fsS "$api/api/settings" | jq -e '.browser == true'
curl -fsS "$api/api/tasks" | jq -e '.tasks == []'
curl -fsS -H 'X-ClipLab: web' -H 'Content-Type: application/json' -d '{"layout":"flat","reserveGB":1}' "$api/api/settings" >/dev/null
test ! -e "$tmp/data/setup-code.txt"
test -s "$tmp/keys/cliplab.key"
test -s "$tmp/data/web.sqlite3"
docker exec -i "$direct" python - <<'PY'
import os
from pathlib import Path
workers = {}
for process in Path('/proc').glob('[0-9]*'):
    try:
        args = (process / 'cmdline').read_bytes().split(b'\0')
        if b'uvicorn' not in args:
            continue
        values = dict(line.split(':', 1) for line in (process / 'status').read_text().splitlines())
        assert int(values['CapEff'], 16) == 0
        workers[args[args.index(b'uvicorn')+1].decode()] = (
            int(values['Uid'].split()[0]), int(values['Gid'].split()[0]), values['Groups'].split())
    except FileNotFoundError:
        continue
assert workers['cliplab_backend.web_main:app'] == (int(os.environ['PUID']), int(os.environ['PGID']), ['101']), workers
assert workers['cliplab_backend.web.portal:app'] == (10002, 10002, []), workers
PY
docker exec -u "$PUID:$PGID" "$direct" python -c "from imageio_ffmpeg import get_ffmpeg_exe; from pathlib import Path; print(get_ffmpeg_exe()); Path('/downloads/check.txt').write_text('ok')"
test "$(cat "$CLIPLAB_MEDIA_PATH/check.txt")" = ok
check_browser() {
  docker exec -i -e HOME=/tmp -u "$2:$2" "$1" python - <<'PY'
import asyncio, tempfile
from pathlib import Path
from cliplab_backend.web.portal import portal
async def test():
    with tempfile.TemporaryDirectory(dir="/profiles") as directory:
        for _ in range(2):
            ctx = await portal.launch(Path(directory))
            page = await ctx.new_page()
            await page.set_content('<p>扫码登录</p>')
            assert await page.screenshot()
            await ctx.close()
        await portal.engine.stop()
asyncio.run(test())
PY
}
check_browser "$direct" 10002
docker stop -t 75 "$direct"
test "$(docker inspect --format '{{.State.ExitCode}}' "$direct")" = 0
docker rm -v "$direct"
# Restore a private profile volume with the UID used by the former browser service.
compose create
docker run --rm -v "$profiles:/profiles" "$image" sh -ec \
  'touch /profiles/legacy && chown 10001:10001 /profiles /profiles/legacy && chmod 700 /profiles'
compose up -d --wait --wait-timeout 120
test "$(compose ps -q | wc -l)" = 1
test "$(compose port cliplab 8765)" = "127.0.0.1:9999"
test -s "$tmp/data/setup-code.txt"
compose exec -T -u 10001:10001 cliplab test -e /profiles/legacy
check_browser "$(compose ps -q cliplab)" 10001
compose down
export CLIPLAB_AUTH=none
compose up -d --wait --wait-timeout 120
test ! -e "$tmp/data/setup-code.txt"
curl -fsS "$api/api/settings" | jq -e '.browser == true and .preferences.layout == "flat"'
compose exec -T -u 10001:10001 cliplab test -e /profiles/legacy
test "$(cat "$CLIPLAB_MEDIA_PATH/check.txt")" = ok
