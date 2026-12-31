import { contextBridge, ipcRenderer } from "electron";
import type {
  AppConfig, BackendStartupState, BatchDownloadResponse, DownloadBatch, LoginPlatform, LoginResult, LoginStates
} from "../src/shared/types.js" with { "resolution-mode": "import" };

const api: Window["cliplab"] = {
  pickDirectory: () => ipcRenderer.invoke("dialog:pick-directory") as Promise<string | null>,
  pickVideoFile: () => ipcRenderer.invoke("dialog:pick-video") as Promise<string | null>,
  getAppConfig: () => ipcRenderer.invoke("config:get") as Promise<AppConfig>,
  getBackendStartupState: () => ipcRenderer.invoke("backend:start-state:get") as Promise<BackendStartupState>,
  setAppConfig: (config: Partial<AppConfig>) => ipcRenderer.invoke("config:set", config) as Promise<AppConfig>,
  getLoginStates: () => ipcRenderer.invoke("login:states") as Promise<LoginStates>,
  login: (platform: LoginPlatform) => ipcRenderer.invoke("login:open", platform) as Promise<LoginResult>,
  removeLogin: (platform: LoginPlatform) => ipcRenderer.invoke("login:remove", platform) as Promise<void>,
  syncLogin: (platform, address, code) => ipcRenderer.invoke("login:sync", platform, address, code) as Promise<boolean>,
  copyCookies: target => {
    if (!navigator.userActivation.isActive) return Promise.reject(new Error("请点击复制按钮。"));
    return ipcRenderer.invoke("login:copy-cookies", target);
  },
  submitDownloads: (batch: DownloadBatch) => ipcRenderer.invoke("downloads:submit", batch) as Promise<BatchDownloadResponse>,
  readClipboardText: () => ipcRenderer.invoke("clipboard:read-text") as Promise<string>,
  openFolder: (targetPath: string) => ipcRenderer.invoke("shell:open-folder", targetPath) as Promise<void>,
  subscribeBackendStartup: (onStateChange: (state: BackendStartupState) => void) => {
    const listener = (_event: Electron.IpcRendererEvent, state: BackendStartupState) => onStateChange(state);
    ipcRenderer.on("backend:startup-state", listener);
    return () => ipcRenderer.removeListener("backend:startup-state", listener);
  },
  subscribeTaskEvents: (url: string, onMessage: (payload: string) => void, onError?: () => void) => {
    const source = new EventSource(url);
    source.onmessage = (event) => onMessage(event.data);
    source.onerror = () => onError?.();
    return () => {
      source.onerror = null;
      source.close();
    };
  }
};

contextBridge.exposeInMainWorld("cliplab", api);
