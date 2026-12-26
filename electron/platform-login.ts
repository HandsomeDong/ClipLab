import { randomUUID } from "node:crypto";
import { existsSync, mkdirSync, readFileSync, renameSync, rmSync, writeFileSync } from "node:fs";
import path from "node:path";
import type { Cookie, SafeStorage } from "electron";
import type { LoginPlatform, LoginState, LoginStates } from "../src/shared/types.js";
import { sites as loginSites, platforms } from "../src/shared/platforms.js";

export { loginSites };

export function assertPlatform(value: unknown): asserts value is LoginPlatform {
  if (typeof value !== "string" || !Object.prototype.hasOwnProperty.call(loginSites, value)) throw new Error("不支持该登录平台。");
}

export function isLoginPage(platform: LoginPlatform, url: string): boolean {
  try {
    const target = new URL(url);
    const domain = loginSites[platform].domain;
    return target.protocol === "https:" && !target.port && !target.username && !target.password
      && (target.hostname === domain || target.hostname.endsWith("." + domain));
  } catch {
    return false;
  }
}

// Anonymous visitors also receive identifiers. Only an account session from
// the official site in the newly opened login window is eligible for saving.
const sessionNames = {
  douyin: new Set(["sessionid", "sessionid_ss", "sid_tt"]),
  // Kuaishou's desktop site selects either "web" or "webday7" as its
  // service ID. A device ID or userId alone does not establish a login.
  kuaishou: new Set([
    "kuaishou.server.web_st", "kuaishou.server.web_ph",
    "kuaishou.server.webday7_st", "kuaishou.server.webday7_ph"
  ]),
  xiaohongshu: new Set(["web_session"]),
  bilibili: new Set(["SESSDATA"]),
  tiktok: new Set(["sessionid", "sessionid_ss", "sid_tt"])
};

type SavedCookie = Pick<Cookie, "name" | "value" | "expirationDate">;
type Encryption = Pick<SafeStorage, "isEncryptionAvailable" | "encryptString" | "decryptString" | "getSelectedStorageBackend">;

function usableCookie(cookie: SavedCookie, now: number): boolean {
  return typeof cookie.name === "string" && /^[\w!#$%&'*+.^|~-]+$/.test(cookie.name)
    && typeof cookie.value === "string" && /^[\x21-\x3a\x3c-\x7e]+$/.test(cookie.value)
    && (cookie.expirationDate === undefined || (Number.isFinite(cookie.expirationDate) && cookie.expirationDate > now));
}

function hasSession(platform: LoginPlatform, entries: SavedCookie[]) {
  return entries.some(({ name, value }) => sessionNames[platform].has(name)
    && !/^(?:0|null|undefined|deleted|false)$/i.test(value));
}

export function loginCookies(platform: LoginPlatform, cookies: Cookie[]): SavedCookie[] | null {
  const site = loginSites[platform];
  const host = "www." + site.domain;
  const entries: SavedCookie[] = [];
  const now = Date.now() / 1000;
  for (const cookie of cookies) {
    const domain = cookie.domain?.toLowerCase().replace(/^\./, "");
    if (domain !== host && !(domain === site.domain && !cookie.hostOnly)) continue;
    if (cookie.path !== "/" || !usableCookie(cookie, now)) continue;
    const { name, value, expirationDate } = cookie;
    entries.push({ name, value, expirationDate });
  }
  return hasSession(platform, entries) ? entries : null;
}

// No login values leave the main process via renderer IPC or the LAN gateway.
// Each platform has a separate encrypted record, independent of manual input.
export class LoginStore {
  constructor(private directory: string, private encryption: Encryption) {}

  available(): boolean {
    return this.encryption.isEncryptionAvailable()
      && (process.platform !== "linux" || this.encryption.getSelectedStorageBackend() !== "basic_text");
  }

  private filename(platform: LoginPlatform) {
    assertPlatform(platform);
    return path.join(this.directory, platform + ".bin");
  }

  save(platform: LoginPlatform, entries: SavedCookie[]) {
    const target = this.filename(platform);
    if (!this.available() || !hasSession(platform, entries) || !entries.every(c => usableCookie(c, Date.now() / 1000))) {
      throw new Error("无法安全保存登录信息。");
    }
    const encrypted = this.encryption.encryptString(JSON.stringify({ version: 1, platform, entries }));
    mkdirSync(this.directory, { recursive: true, mode: 0o700 });
    const pending = target + "." + randomUUID() + ".tmp";
    try {
      writeFileSync(pending, encrypted, { mode: 0o600, flag: "wx" });
      renameSync(pending, target);
    } finally {
      rmSync(pending, { force: true });
    }
  }

  private read(platform: LoginPlatform): { state: LoginState; header?: string } {
    const file = this.filename(platform);
    if (!existsSync(file)) return { state: "manual" };
    try {
      if (!this.available()) return { state: "unavailable" };
      const data = JSON.parse(this.encryption.decryptString(readFileSync(file)));
      if (data.version !== 1 || data.platform !== platform || !Array.isArray(data.entries)) return { state: "unavailable" };
      const now = Date.now() / 1000;
      const entries: SavedCookie[] = data.entries.filter((c: SavedCookie) => usableCookie(c, now));
      if (!hasSession(platform, entries)) return { state: "expired" };
      return { state: "saved", header: entries.map(c => c.name + "=" + c.value).join("; ") };
    } catch {
      return { state: "unavailable" };
    }
  }

  states(): LoginStates {
    return Object.fromEntries(platforms.map(id => [id, this.read(id).state])) as LoginStates;
  }

  forDownload(platform: LoginPlatform, manual: string): string {
    const { state, header } = this.read(platform);
    // Never silently switch accounts when a saved login stops working.
    if (state === "manual") return manual.trim();
    if (state === "saved" && header) return header;
    throw new Error(loginSites[platform].name + "登录已失效，请在设置中重新扫码或切换为手动填写。");
  }

  remove(platform: LoginPlatform) {
    rmSync(this.filename(platform), { force: true });
  }
}
