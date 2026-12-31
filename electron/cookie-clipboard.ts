import { cookieKey, platforms, type LoginPlatform } from "../src/shared/platforms.js";
import { encodeCookies, validCookieHeader, type CookieEntry } from "../src/shared/cookie-transfer.js";
import type { AppConfig, CopyCookiesResult } from "../src/shared/types.js";
import { assertPlatform, type LoginStore } from "./platform-login.js";

// Only the accounts explicitly saved in ClipLab. Never query browser profiles or
// forward the clipboard contents to the renderer, even on a partial failure.
export function copyCookies(target: unknown, config: AppConfig, logins: Pick<LoginStore, "forDownload">,
    write: (text: string) => void): CopyCookiesResult {
  if (target !== "all") assertPlatform(target);
  const entries: CookieEntry[] = [];
  const skipped: LoginPlatform[] = [];
  for (const id of target === "all" ? platforms : [target]) {
    try {
      const value = logins.forDownload(id, config[cookieKey(id)] || "");
      if (!value) continue;
      if (validCookieHeader(value)) entries.push([id, value]);
      else skipped.push(id);
    } catch {
      // An expired saved login must not silently fall back to a different account.
      skipped.push(id);
    }
  }
  if (entries.length) write(target === "all" ? encodeCookies(entries) : entries[0][1]);
  return { copied: entries.map(([id]) => id), skipped };
}
