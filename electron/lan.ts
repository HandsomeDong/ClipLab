import { createServer, type Server } from "node:http";
import { networkInterfaces } from "node:os";
import { createSocket } from "node:dgram";
import { readFileSync, appendFileSync, statSync, writeFileSync } from "node:fs";
import { app } from "electron";
import path from "node:path";

function recordLan(event: string) {
  const file = path.join(app.getPath("userData"), "lan-status.log");
  try {
    const line = new Date().toISOString() + " " + event + "\n";
    if ((statSync(file, { throwIfNoEntry: false })?.size ?? 0) > 65536) writeFileSync(file, line);
    else appendFileSync(file, line);
  } catch { /* Logging must never block requests. */ }
}

import type { AppConfig } from "../src/shared/types.js";

let server: Server | undefined;
let address = "";
const issued = new Set<string>();
const port = 8765;
const ipNumber = (ip: string) => ip.split(".").reduce((n, octet) => (n << 8) | Number(octet), 0);

async function lanInterface() {
  const socket = createSocket("udp4");
  const ip = await new Promise<string>((resolve) => {
    socket.once("error", () => resolve(""));
    socket.connect(53, "1.1.1.1", () => resolve(socket.address().address));
  }).finally(() => socket.close());
  const candidates = Object.values(networkInterfaces()).flat().filter(
    (nic) => nic && !nic.internal && nic.family === "IPv4" && /^(10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.)/.test(nic.address)
  );
  return candidates.find(nic => nic?.address === ip) ?? candidates.find(nic => nic?.address.startsWith("192.168.0.")) ?? candidates[0];
}

export function lanAddress() { return address; }

export async function setLan(enabled: boolean, config: () => AppConfig) {
  if (!enabled) {
    server?.close();
    server?.closeAllConnections();
    server = undefined;
    address = "";
    issued.clear();
    return "";
  }
  if (server) return address;
  const nic = await lanInterface();
  if (!nic) throw new Error("未找到可用的局域网 IPv4 地址");
  const host = nic.address + ":" + port;
  const origin = "http://" + host;
  const mask = ipNumber(nic.netmask);
  const listener = createServer(async (req, res) => {
    const route = req.url?.split("?")[0];
    const isPage = ["/", "/remote", "/remote/"].includes(route || "");
    res.once("finish", () => recordLan((isPage ? "page " : "api ") + res.statusCode));
    const reply = (status: number, data: unknown) => {
      res.writeHead(status, {"Content-Type":"application/json; charset=utf-8","Cache-Control":"no-store"});
      res.end(JSON.stringify(data));
    };
    const peer = req.socket.remoteAddress || "";
    if (!peer || (ipNumber(peer) & mask) !== (ipNumber(nic.address) & mask) ||
        req.headers.host !== host || (req.headers.origin && req.headers.origin !== origin)) {
      return reply(403, {detail:"仅允许同一局域网访问"});
    }
    try {
      if ((req.method === "GET" || req.method === "HEAD") && isPage) {
        const page = readFileSync(new URL("../../dist/remote.html", import.meta.url));
        res.writeHead(200, {"Content-Type":"text/html; charset=utf-8","Cache-Control":"no-store","X-Frame-Options":"DENY","Content-Length":page.length,"Connection":"close"});
        res.end(page);
        return;
      }
      const endpoint = "http://127.0.0.1:8765/api/tasks/";
      let response: Response;
      if (req.method === "POST" && req.url === "/api/tasks/download") {
        if (req.headers["content-type"]?.split(";")[0] !== "application/json") return reply(415, {});
        let body = "";
        req.setEncoding("utf8");
        for await (const chunk of req) {
          body += chunk;
          if (body.length > 8192) return reply(413, {detail:"分享内容过长"});
        }
        const input = JSON.parse(body)?.shareUrl;
        const link = typeof input === "string" && input.match(/https?:\/\/[^\s<>"{}|\\^\x60\[\]]+/i)?.[0];
        if (!link || !/^https?:\/\/(?:[a-z0-9-]+\.)*(?:douyin\.com|iesdouyin\.com|kuaishou\.com|chenzhongtech\.com)\//i.test(link))
          return reply(400, {detail:"请粘贴抖音或快手分享链接"});
        response = await fetch(endpoint + "download", {method:"POST", headers:{"Content-Type":"application/json","x-cliplab-source":"remote_web"},
          body:JSON.stringify({shareUrl:link, outputDirectory:config().downloadOutputDirectory}), signal:AbortSignal.timeout(8000)});
      } else {
        const id = req.url?.match(/^\/api\/tasks\/([a-f0-9-]{36})$/)?.[1];
        if (req.method !== "GET" || !id || !issued.has(id)) return reply(404, {});
        response = await fetch(endpoint + id, {signal:AbortSignal.timeout(5000)});
      }
      if (!response.ok) return reply(response.status, {detail:"任务不可用，请查看桌面端"});
      const {id,status,progress} = await response.json();
      issued.add(id);
      if (issued.size > 500) issued.delete(issued.values().next().value!);
      reply(200, {id,status,progress});
    } catch (error) {
      reply(error instanceof SyntaxError ? 400 : 503, {detail:"请检查提交内容和桌面端连接"});
    }
  });
  listener.on("connection", socket => {
    recordLan("connected");
    socket.once("close", () => recordLan("closed in=" + socket.bytesRead + " out=" + socket.bytesWritten));
  });
  listener.on("clientError", (error: Error & {rawPacket?: Buffer}, socket) => {
    recordLan(error.rawPacket?.[0] === 22 ? "HTTPS attempted on HTTP port" : "invalid HTTP");
    socket.destroy();
  });
  await new Promise<void>((resolve,reject) => {
    listener.once("error", reject);
    listener.listen(port, nic.address, resolve);
  });
  server = listener;
  address = origin;
  return address;
}
