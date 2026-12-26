import { randomUUID } from "node:crypto";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { BrowserWindow, screen, session, WebContentsView } from "electron";
import { isLoginPage, loginCookies, loginSites, type LoginStore } from "./platform-login.js";
import type { LoginPlatform, LoginResult } from "../src/shared/types.js";

const HEADER = 82;
const LOGIN_TIMEOUT = 5 * 60 * 1000;
const here = path.dirname(fileURLToPath(import.meta.url));
let active: BrowserWindow | null = null;

export async function openLogin(parent: BrowserWindow, platform: LoginPlatform, store: LoginStore): Promise<LoginResult> {
  if (active && !active.isDestroyed()) {
    active.focus();
    return "cancelled";
  }
  if (!store.available()) return "unavailable";

  const site = loginSites[platform];
  const workArea = screen.getDisplayMatching(parent.getBounds()).workAreaSize;
  const isolated = session.fromPartition("login-" + randomUUID(), { cache: false });
  isolated.setPermissionRequestHandler((_contents, _permission, answer) => answer(false));
  isolated.setPermissionCheckHandler(() => false);
  isolated.on("will-download", event => event.preventDefault());
  isolated.webRequest.onBeforeRequest((request, respond) => {
    const page = request.resourceType === "mainFrame";
    const allowed = page ? isLoginPage(platform, request.url) : /^(https:|wss:|data:|blob:|about:)/i.test(request.url);
    respond({ cancel: !allowed });
  });

  // Only the local toolbar has a preload. The official website lives in a
  // separate sandboxed view with no IPC bridge and a fresh in-memory session.
  const dialog = new BrowserWindow({
    parent, modal: true, show: false, autoHideMenuBar: true,
    title: site.name + "登录 · ClipLab", backgroundColor: "#f5f6fb",
    width: Math.min(1240, workArea.width - 24), height: Math.min(810, workArea.height - 24),
    minWidth: 780, minHeight: 570, fullscreenable: false,
    webPreferences: {
      sandbox: true, contextIsolation: true, nodeIntegration: false, devTools: false,
      preload: path.join(here, "login-preload.cjs")
    }
  });
  active = dialog;
  const view = new WebContentsView({
    webPreferences: {
      session: isolated, sandbox: true, nodeIntegration: false, contextIsolation: true,
      webSecurity: true, webviewTag: false, devTools: false, disableDialogs: true
    }
  });
  const page = view.webContents;
  page.setAudioMuted(true);
  page.setWindowOpenHandler(() => ({ action: "deny" }));
  page.on("will-navigate", event => {
    if (!isLoginPage(platform, event.url)) event.preventDefault();
  });
  page.on("will-redirect", event => {
    if (event.isMainFrame && !isLoginPage(platform, event.url)) event.preventDefault();
  });
  dialog.webContents.setWindowOpenHandler(() => ({ action: "deny" }));
  dialog.webContents.on("will-navigate", event => event.preventDefault());
  dialog.contentView.addChildView(view);
  const layout = () => {
    if (page.isDestroyed() || dialog.isDestroyed()) return;
    const { width, height } = dialog.getContentBounds();
    view.setBounds({ x: 0, y: HEADER, width, height: Math.max(0, height - HEADER) });
    // Account controls sit at the right edge of these desktop layouts. Keep
    // them visible on small screens without scaling ClipLab's own toolbar.
    const desktopWidth = platform === "kuaishou" ? 1392 : 1280;
    page.setZoomFactor(Math.min(1, width / desktopWidth));
  };
  layout();
  dialog.on("resize", layout);
  page.on("dom-ready", layout);

  return new Promise<LoginResult>(resolve => {
    let done = false;
    let pending: NodeJS.Timeout | undefined;
    const timeout = setTimeout(() => finish("timeout"), LOGIN_TIMEOUT);
    function finish(result: LoginResult) {
      if (done) return;
      done = true;
      clearTimeout(timeout);
      clearTimeout(pending);
      isolated.cookies.off("changed", onCookie);
      active = null;
      if (!page.isDestroyed()) page.close({ waitForBeforeUnload: false });
      if (!dialog.isDestroyed()) dialog.destroy();
      void isolated.clearStorageData().catch(() => {});
      void isolated.closeAllConnections().catch(() => {});
      resolve(result);
    }
    const message = (text: string, error = false) => {
      if (done || dialog.isDestroyed() || page.isDestroyed()) return;
      const url = page.getURL();
      const host = new URL(isLoginPage(platform, url) ? url : site.url).hostname;
      dialog.webContents.send("login:message", { text, host, error });
    };
    const instructions = "在官网点「登录」并扫码，按提示完成验证。登录信息会自动加密保存在本机。";
    async function confirmXiaohongshu() {
      // A guest can also have a web_session. The site sometimes removes
      // its hydration state after rendering, so also check the signed-in UI.
      const loggedIn = await page.executeJavaScript(`(() => {
        const user = window.__INITIAL_STATE__?.user;
        return user?.loggedIn === true || user?.userInfo?.guest === false ||
          !!document.querySelector('.side-bar .user a[href^="/user/profile/"], .side-bar a.user[href^="/user/profile/"]');
      })()`).catch(() => false);
      if (loggedIn === true || done) return loggedIn === true;
      // Ask the official site for a fresh login flag within the same ephemeral session.
      // A user might still be on /login when the cookie change event fires.
      try {
        const response = await isolated.fetch("https://www.xiaohongshu.com/explore", {
          redirect: "error", credentials: "include", cache: "no-store", signal: AbortSignal.timeout(6500)
        });
        return response.ok && /"loggedIn"\s*:\s*true\b/.test(await response.text());
      } catch {
        return false;
      }
    }
    async function check(manual = false) {
      if (done) return;
      try {
        if (!isLoginPage(platform, page.getURL())) {
          if (manual) message("请先等待官方页面加载完成。", true);
          return;
        }
        const cookies = await isolated.cookies.get({ url: "https://www." + site.domain + "/" });
        if (done || page.isDestroyed() || !isLoginPage(platform, page.getURL())) return;
        let entries = loginCookies(platform, cookies);
        if (!entries) {
          if (manual) {
            message(platform === "kuaishou"
              ? "未检测到可用的快手登录信息。若已显示头像，请刷新后再检测，或切换为手动填写。"
              : "尚未检测到登录状态，请在手机上确认或完成官网要求的验证。", true);
          }
          return;
        }
        if (platform === "xiaohongshu") {
          const loggedIn = await confirmXiaohongshu();
          if (done || page.isDestroyed() || !isLoginPage(platform, page.getURL())) return;
          if (loggedIn !== true) {
            if (manual) message("小红书尚未确认登录。若已出现头像，请刷新后再次检测。", true);
            return;
          }
          const fresh = await isolated.cookies.get({ url: "https://www." + site.domain + "/" });
          entries = loginCookies(platform, fresh);
          if (!entries || done || page.isDestroyed() || !isLoginPage(platform, page.getURL())) return;
        }
        store.save(platform, entries);
        finish("saved");
      } catch {
        finish("failed");
      }
    }
    function checkSoon() {
      if (done || pending) return;
      // Let the site's login response finish setting its related cookies.
      pending = setTimeout(() => {
        pending = undefined;
        void check();
      }, 1100);
    }
    function onCookie(_event: Electron.Event, cookie: Electron.Cookie, _cause: string, removed: boolean) {
      if (done || removed || !loginCookies(platform, [cookie])) return;
      // Do not let an earlier visitor-page timer race the final login response.
      clearTimeout(pending);
      pending = undefined;
      checkSoon();
    }
    function loadSite() {
      if (done) return;
      message("正在打开" + site.name + "官网…");
      void page.loadURL(site.url).catch(() => {
        if (!done && !page.isDestroyed() && !page.isLoading()) message("官网加载失败，请检查网络后刷新，或关闭窗口改用手动填写。", true);
      });
    }

    isolated.cookies.on("changed", onCookie);
    dialog.once("closed", () => finish("cancelled"));
    parent.once("closed", cancelLogin);
    dialog.once("closed", () => parent.off("closed", cancelLogin));
    function cancelLogin() { finish("cancelled"); }
    page.on("did-navigate", () => message(instructions));
    page.on("did-finish-load", checkSoon);
    page.on("did-navigate-in-page", checkSoon);
    page.on("did-fail-load", (_event, code, _description, _url, mainFrame) => {
      if (mainFrame && code !== -3) message("页面加载失败，请检查网络后刷新或改用手动填写。", true);
    });
    page.once("render-process-gone", () => finish("failed"));
    dialog.webContents.once("render-process-gone", () => finish("failed"));
    for (const contents of [page, dialog.webContents]) {
      contents.on("before-input-event", (event, input) => {
        if (input.type === "keyDown" && input.key === "Escape") {
          event.preventDefault();
          finish("cancelled");
        }
      });
    }
    dialog.webContents.ipc.on("login:action", (event, action: unknown) => {
      if (done || event.senderFrame !== dialog.webContents.mainFrame) return;
      if (action === "cancel") finish("cancelled");
      if (action === "refresh") loadSite();
      if (action === "check") void check(true);
    });
    void dialog.loadFile(path.resolve(here, "../../dist/login.html"), { query: { platform, name: site.name } })
      .then(() => {
        if (done) return;
        dialog.show();
        loadSite();
      })
      .catch(() => finish("failed"));
  });
}
