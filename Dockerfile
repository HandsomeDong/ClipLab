FROM node:22-bookworm-slim AS ui
WORKDIR /src
ENV ELECTRON_SKIP_BINARY_DOWNLOAD=1
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY tsconfig*.json ./
COPY src ./src
COPY web ./web
RUN npm run build:web

FROM python:3.12-slim-bookworm@sha256:632b142d1919e68b62ff253ce73cec78dc0ea7ae7809f096f50e36311ac3d0b2 AS python-base
FROM python-base AS dependencies
COPY web/requirements.txt /tmp/requirements.txt
COPY web/browser-requirements.txt /tmp/browser-requirements.txt
RUN python -m pip install --no-cache-dir --no-compile --only-binary=:all: --require-hashes \
    --target /opt/deps -r /tmp/requirements.txt -r /tmp/browser-requirements.txt

FROM python-base
WORKDIR /app
ENV PYTHONPATH=/app/backend:/opt/deps PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    CLIPLAB_APP_DATA=/data CLIPLAB_KEY_DIR=/keys CLIPLAB_DOWNLOAD_DIR=/downloads \
    CLIPLAB_REQUIRE_MOUNTS=1 TZ=Asia/Shanghai PLAYWRIGHT_BROWSERS_PATH=/opt/browsers \
    PUID=10001 PGID=10001 CLIPLAB_AUTH=password
COPY --from=dependencies /opt/deps /opt/deps
RUN apt-get update && apt-get install -y --no-install-recommends tini libatomic1 fonts-wqy-zenhei \
    && python -m playwright install --with-deps --no-shell chromium \
    && rm -rf /var/lib/apt/lists/* && install -d -m 700 -o 10002 -g 10002 /profiles
COPY --from=ui /src/web-dist /app/web-dist
COPY backend/cliplab_backend /app/backend/cliplab_backend
# A named volume overrides this anonymous volume on Compose installs and upgrades.
VOLUME ["/profiles"]
EXPOSE 8765
ENTRYPOINT ["/usr/bin/tini", "-s", "--"]
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD ["python","-I","-c","from urllib.request import ProxyHandler, build_opener; build_opener(ProxyHandler({})).open('http://127.0.0.1:8765/api/health', timeout=3)"]
CMD ["python","-I","-u","/app/backend/cliplab_backend/web/container.py"]
