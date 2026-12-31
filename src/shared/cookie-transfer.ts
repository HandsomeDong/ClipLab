import { platforms, type LoginPlatform } from "./platforms.js";

// A single pasteable line. Keep values opaque, including '=' and percent escapes.
const format = "ClipLab-Cookies/1";
const maxHeader = 32768;
export const maxCookieBundle = 128 + platforms.length * (maxHeader * 2 + 64);
export type CookieEntry = [LoginPlatform, string];

export function validCookieHeader(value: unknown): value is string {
  return typeof value === "string" && !!value && value.length <= maxHeader && !/[^\x20-\x7e]/.test(value)
    && value.replace(/;\s*$/, "").split(";").every(pair => /^[\w!#$%&'*+.^|`~-]+=/.test(pair.trim()));
}

export function encodeCookies(cookies: CookieEntry[]) {
  return JSON.stringify({ format, cookies });
}

export function parseCookies(text: string): CookieEntry[] | null {
  if (!text || text.length > maxCookieBundle) return null;
  try {
    const parsed = JSON.parse(text);
    if (parsed?.format !== format || Object.keys(parsed).length !== 2 || !Array.isArray(parsed.cookies)
        || !parsed.cookies.length || parsed.cookies.length > platforms.length) return null;
    const seen = new Set<LoginPlatform>();
    for (const entry of parsed.cookies) {
      if (!Array.isArray(entry) || entry.length !== 2 || !platforms.includes(entry[0]) ||
          seen.has(entry[0]) || !validCookieHeader(entry[1])) return null;
      seen.add(entry[0]);
    }
    return parsed.cookies;
  } catch {
    // Do not surface a JSON parser error containing the pasted text.
    return null;
  }
}
