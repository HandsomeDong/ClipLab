import type { LoginPlatform, CookieKey } from "./platforms.js";
export type { LoginPlatform, CookieKey } from "./platforms.js";

export type CopyCookiesResult = { copied: LoginPlatform[]; skipped: LoginPlatform[] };

export type TaskType = "download" | "remove_watermark";
export type TaskStatus =
  | "queued"
  | "running"
  | "succeeded"
  | "failed"
  | "canceled"
  | "interrupted";

export interface AppConfig extends Partial<Record<CookieKey, string>> {
  downloadOutputDirectory: string;
  backendUrl: string;
  lanEnabled?: boolean;
  lanAddress?: string;
}

export type LoginState = "manual" | "saved" | "expired" | "unavailable";
export type LoginStates = Record<LoginPlatform, LoginState>;
export type LoginResult = "saved" | "cancelled" | "timeout" | "unavailable" | "failed";

export interface DownloadBatch {
  shareUrls: string[];
  outputDirectory: string;
}

export type BackendStartupPhase =
  | "idle"
  | "checking"
  | "cleaning"
  | "starting"
  | "waiting"
  | "waiting_external"
  | "online"
  | "offline"
  | "error";

export interface BackendStartupState {
  phase: BackendStartupPhase;
  label: string;
  detail: string;
  progress: number;
  managed: boolean;
  updatedAt: string;
}

export interface MediaSource {
  platform: string;
  shareUrl: string;
  resolvedId: string;
  title: string;
  author: string;
  duration: number;
  coverUrl?: string | null;
  downloadUrl?: string | null;
  mediaType?: "video" | "gallery";
  imageUrls?: string[];
  audioUrl?: string | null;
  videoSegments?: string[];
}

export interface ResolveLinkResponse {
  type: "single" | "batch";
  media: MediaSource | null;
  mediaList: MediaSource[];
  userId: string | null;
  userName: string | null;
  fanCount: number;
  photoCount: number;
}

export interface BatchTaskError {
  input: string;
  error: string;
}

export interface BatchDownloadResponse {
  tasks: TaskRecord[];
  failed: BatchTaskError[];
}

export interface ClearHistoryResponse {
  clearedTasks: number;
  clearedLogs: number;
}

export type WatermarkMode = "subtitle" | "smart" | "box";

export interface WatermarkRegion {
  x: number;
  y: number;
  width: number;
  height: number;
}

export interface ModelPackage {
  id: string;
  version: string;
  size: number;
  installed: boolean;
  downloadStatus: "idle" | "downloading" | "failed" | "ready";
  checksum?: string | null;
  canDownload?: boolean;
  description: string;
}

export interface TaskMetadata {
  platform?: LoginPlatform;
  mediaType?: "video" | "gallery";
  mediaTitle?: string;
  imageCount?: number;
  audioSaved?: boolean;
  audioMerged?: boolean;
  maskMode?: WatermarkMode | "auto" | "subtitle_all";
  engine?: string;
  encoder?: string;
  totalFrames?: number;
  repairedFrames?: number;
  elapsedSeconds?: number;
  warnings?: string[];
  [key: string]: unknown;
}

export interface TaskRecord {
  id: string;
  type: TaskType;
  status: TaskStatus;
  progress: number;
  input: string;
  outputPath?: string | null;
  errorCode?: string | null;
  errorMessage?: string | null;
  createdAt: string;
  updatedAt: string;
  metadata: TaskMetadata;
}

export interface LogRecord {
  id: string;
  level: "info" | "warning" | "error";
  source: "desktop" | "api" | "task" | "remote_web";
  message: string;
  createdAt: string;
  taskId?: string | null;
  context: Record<string, unknown>;
}

export interface ServerInfo {
  appName: string;
  localApiUrl: string;
  remoteSubmitUrls: string[];
  remoteWebUrls: string[];
}

declare global {
  interface Window {
    cliplab: {
      pickDirectory: () => Promise<string | null>;
      pickVideoFile: () => Promise<string | null>;
      getAppConfig: () => Promise<AppConfig>;
      getBackendStartupState: () => Promise<BackendStartupState>;
      setAppConfig: (config: Partial<AppConfig>) => Promise<AppConfig>;
      getLoginStates: () => Promise<LoginStates>;
      login: (platform: LoginPlatform) => Promise<LoginResult>;
      removeLogin: (platform: LoginPlatform) => Promise<void>;
      syncLogin: (platform: LoginPlatform, address: string, code: string) => Promise<boolean>;
      copyCookies: (target: LoginPlatform | "all") => Promise<CopyCookiesResult>;
      submitDownloads: (batch: DownloadBatch) => Promise<BatchDownloadResponse>;
      readClipboardText: () => Promise<string>;
      openFolder: (path: string) => Promise<void>;
      subscribeBackendStartup: (onStateChange: (state: BackendStartupState) => void) => () => void;
      subscribeTaskEvents: (url: string, onMessage: (payload: string) => void, onError?: () => void) => () => void;
    };
  }
}
