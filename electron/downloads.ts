import { cookieKey, emptyCookies, firstShareLink } from "../src/shared/platforms.js";
import type { AppConfig, BatchDownloadResponse, DownloadBatch, LoginPlatform } from "../src/shared/types.js";
import type { LoginStore } from "./platform-login.js";

export function localBackend(url: URL): boolean {
  return ["http:", "https:"].includes(url.protocol) && ["127.0.0.1", "localhost", "[::1]"].includes(url.hostname)
    && !url.username && !url.password;
}

function requestedPlatforms(shareUrls: string[]) {
  const requested = new Set<LoginPlatform>();
  for (const text of shareUrls) {
    const share = firstShareLink(text);
    if (share) requested.add(share.platform);
  }
  return requested;
}

export async function submitDownloads(
  batch: DownloadBatch, config: AppConfig, store: LoginStore
): Promise<BatchDownloadResponse> {
  if (!Array.isArray(batch?.shareUrls) || !batch.shareUrls.every(s => typeof s === "string") ||
      typeof batch.outputDirectory !== "string") throw new Error("下载参数不完整。");
  const endpoint = new URL(config.backendUrl.replace(/\/+$/, "") + "/api/tasks/download/batch");
  const platforms = requestedPlatforms(batch.shareUrls);
  const body = { shareUrls: batch.shareUrls, outputDirectory: batch.outputDirectory, ...emptyCookies };
  for (const platform of platforms) {
    const key = cookieKey(platform);
    const header = store.forDownload(platform, config[key] || "");
    if (header && !localBackend(endpoint)) throw new Error("为保护登录信息，带 Cookie 的下载仅支持本机后端。");
    if (/[^\x20-\x7e]/.test(header)) throw new Error("手动填写的 Cookie 含有换行或无效字符，请检查后重试。");
    body[key] = header;
  }

  // Keep the saved login outside the renderer, and never follow a backend
  // redirect that would replay the request body at a different address.
  let response: Response;
  try {
    response = await fetch(endpoint, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
      redirect: "error", signal: AbortSignal.timeout(30000)
    });
  } catch {
    throw new Error("无法连接下载服务，请检查后端状态。");
  }
  if (!response.ok) throw new Error("提交下载任务失败，请检查后端状态或输入内容。");
  return response.json() as Promise<BatchDownloadResponse>;
}
