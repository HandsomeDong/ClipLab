import type { LoginPlatform } from "../../src/shared/platforms";

export const localTest = import.meta.env.VITE_LOCAL_TEST === "1";
export class ApiError extends Error {
  constructor(message: string, readonly status: number) { super(message); }
}

export type JobStatus = "queued" | "running" | "succeeded" | "failed" | "canceled";
export type Job = {
  id: string; platform: LoginPlatform; link: string; status: JobStatus; progress: number;
  title: string; path: string; bytes: number; message: string; created: number; folder: string;
};
export type Feed = { tasks: Job[]; counts: Partial<Record<JobStatus | "today", number>>; paused: string };
export type Session = { authenticated: boolean; setup: boolean; passwordless?: boolean };
export type Preferences = { layout: "flat" | "platform" | "month"; concurrency: number; reserveGB: number; retentionDays: number };
export type SettingsData = {
  preferences: Preferences; free: number; total: number; cookies: Record<LoginPlatform, boolean>;
  browser: boolean; profiles: Record<LoginPlatform, boolean>;
  accounts: Record<LoginPlatform, "" | "browser" | "manual" | "desktop" | "qr">;
  tokenSet: boolean; directory: string;
};
export type SubmitResult = { message: string; tasks: { id: string }[]; failed: { index: number; error: string }[] };

export async function api<T>(url: string, body?: unknown, timeout = 20000): Promise<T> {
  let res: Response;
  try {
    res = await fetch("/api/" + url, {
      method: body === undefined ? "GET" : "POST",
      headers: { "X-ClipLab": "web", "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
      signal: AbortSignal.timeout?.(timeout)
    });
  } catch {
    throw new ApiError(localTest ? "暂时无法连接本机测试服务。" : "暂时无法连接 NAS，请检查 Wi-Fi 后重试。", 0);
  }
  if (res.status === 401 && url !== "login" && url !== "password") window.dispatchEvent(new Event("signed-out"));
  const data = await res.json().catch(() => null);
  if (!res.ok || !data) throw new ApiError(data?.detail || "请求失败，请稍后重试。", res.status);
  return data;
}

export function bytes(n: number) {
  if (!n) return "0 B";
  const level = Math.min(4, Math.floor(Math.log(n) / Math.log(1024)));
  return (n / 1024 ** level).toFixed(level ? 1 : 0) + " " + ["B", "KB", "MB", "GB", "TB"][level];
}
