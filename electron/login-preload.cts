import { ipcRenderer } from "electron";

// This script is only installed on the local toolbar, never on the website.
window.addEventListener("DOMContentLoaded", () => {
  const douyin = new URLSearchParams(location.search).get("platform") === "douyin";
  document.getElementById("title")!.textContent = (douyin ? "抖音" : "快手") + "扫码登录";
  for (const action of ["cancel", "refresh", "check"]) {
    document.getElementById(action)!.addEventListener("click", () => ipcRenderer.send("login:action", action));
  }
  ipcRenderer.on("login:message", (_event, data: { text: string; host: string; error: boolean }) => {
    document.getElementById("host")!.textContent = data.host;
    const status = document.getElementById("message")!;
    status.textContent = data.text;
    status.classList.toggle("error", data.error);
  });
});
