import { createCipheriv, createDecipheriv, randomBytes } from "node:crypto";
import { request as httpRequest } from "node:http";
import { request as httpsRequest } from "node:https";
import { isIPv4 } from "node:net";
import type { LoginPlatform } from "../src/shared/types.js";
import { assertPlatform, type LoginStore } from "./platform-login.js";

export function pairingTarget(address: string) {
  if (typeof address !== "string" || address.length > 160 ||
      !/^https?:\/\/(?:\d{1,3}\.){3}\d{1,3}(?::\d{1,5})?\/?$/.test(address)) {
    throw new Error("请填写本机或 NAS 的内网 IPv4 地址和端口。");
  }
  const url = new URL(address);
  const host = url.hostname;
  if (!isIPv4(host) || !/^(127\.0\.0\.1$|10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.)/.test(host)
      || address.split("/")[2].split(":")[0] !== host || url.port === "0") {
    throw new Error("只允许本机或局域网 IPv4 地址。");
  }
  return url.origin;
}

function deliver(origin: string, data: string): Promise<string> {
  return new Promise((resolve, reject) => {
    const send = origin.startsWith("https:") ? httpsRequest : httpRequest;
    // Use one direct connection, no redirects, proxies or renderer fetch.
    const request = send(origin + "/api/pair/import", {
      method: "POST", agent: false, signal: AbortSignal.timeout(40000),
      headers: { "Content-Type": "application/json", "Content-Length": Buffer.byteLength(data), "X-ClipLab": "web" }
    }, response => {
      let text = "";
      response.setEncoding("utf8");
      response.on("error", reject);
      response.on("data", chunk => {
        text += chunk;
        if (text.length > 2048) request.destroy(new Error("response too large"));
      });
      response.on("end", () => {
        if (response.statusCode !== 200) return reject(new Error(String(response.statusCode)));
        try { resolve(JSON.parse(text).receipt); } catch { reject(new Error("invalid receipt")); }
      });
    });
    request.on("error", reject);
    request.end(data);
  });
}

export async function syncLogin(platform: LoginPlatform, address: string, code: string,
    store: Pick<LoginStore, "forDownload">, confirm: (target: string) => Promise<boolean>) {
  assertPlatform(platform);
  const origin = pairingTarget(address);
  const parts = typeof code === "string" && code.length < 140 ? code.split(".") : [];
  const [version, provider, ticket, key] = parts;
  if (parts.length !== 4 || version !== "CL1" || provider !== platform || !/^[a-f0-9]{32}$/.test(ticket)
      || !/^[A-Za-z0-9_-]{43}$/.test(key)) throw new Error("配对码不完整或与所选平台不符。");
  if (!await confirm(origin)) return false;
  const cookie = store.forDownload(platform, "");
  if (!cookie || cookie.length > 32768) throw new Error("当前登录不可用，请重新登录。");
  const secret = Buffer.from(key, "base64url");
  const aad = "ClipLab/pair/v1/" + platform + "/" + ticket;
  try {
    const nonce = randomBytes(12);
    const cipher = createCipheriv("aes-256-gcm", secret, nonce);
    cipher.setAAD(Buffer.from(aad));
    const payload = Buffer.concat([nonce, cipher.update(cookie, "ascii"), cipher.final(), cipher.getAuthTag()]).toString("base64");
    const receipt = Buffer.from(await deliver(origin, JSON.stringify({ ticket, payload })), "base64");
    if (receipt.length !== 12 + 5 + 16) throw new Error("invalid receipt");
    const decrypt = createDecipheriv("aes-256-gcm", secret, receipt.subarray(0, 12), { authTagLength: 16 });
    decrypt.setAAD(Buffer.from(aad + "/result"));
    decrypt.setAuthTag(receipt.subarray(-16));
    if (Buffer.concat([decrypt.update(receipt.subarray(12, -16)), decrypt.final()]).toString() !== "saved") {
      throw new Error("invalid receipt");
    }
    return true;
  } catch (error) {
    const status = (error as Error).message;
    if (status === "409") throw new Error("接收端未能确认平台登录，原有账号保留。请在官网完成验证后重新配对。");
    if (status === "410" || status === "400") throw new Error("配对码无效或已过期，请在网页重新配对。");
    throw new Error("未收到有效的保存确认，请检查接收地址并查看网页中的配对结果。");
  } finally {
    secret.fill(0);
  }
}
