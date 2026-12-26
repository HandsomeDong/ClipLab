import { cookieKey, emptyCookies, platforms, type CookieKey } from "../shared/platforms";
import { useCallback, useEffect, useMemo, useRef, useState, type PointerEvent } from "react";
import {
  CircleAlert, Eraser, FileVideo, Folder, FolderOpen, Info, ListChecks, Pause, Play, Plus, RefreshCw,
  RotateCcw, RotateCw, ScanLine, ScrollText, Trash2, X
} from "lucide-react";
import { DownloadPanel, DownloadTips } from "./components/DownloadPanel";
import { LogPanel } from "./components/LogPanel";
import { SettingsPanel } from "./components/SettingsPanel";
import { Sidebar, pages, type View } from "./components/Sidebar";
import { isActive, RecentTasks, TaskList } from "./components/TaskList";
import { useTaskEvents } from "./hooks/useTaskEvents";
import type {
  AppConfig,
  BackendStartupState,
  ClearHistoryResponse,
  LogRecord,
  ModelPackage,
  ServerInfo,
  TaskRecord,
  WatermarkMode,
  WatermarkRegion
} from "../shared/types";

const emptyConfig: AppConfig = {
  downloadOutputDirectory: "",
  backendUrl: "http://127.0.0.1:8765",
  ...emptyCookies
};

const emptyBackendStartupState: BackendStartupState = {
  phase: "checking",
  label: "检测后端状态",
  detail: "正在读取后端启动状态。",
  progress: 5,
  managed: false,
  updatedAt: ""
};

function toSafeFileUrl(filePath: string) {
  if (!filePath) {
    return "";
  }

  try {
    const normalized = filePath.replace(/\\/g, "/");
    const encodedPath = normalized
      .split("/")
      .map((segment, index) => {
        if (segment === "") {
          return index === 0 ? "" : segment;
        }
        return encodeURIComponent(segment);
      })
      .join("/")
      .replace(/^([A-Za-z])%3A/i, "$1:");

    if (normalized.startsWith("/")) {
      return `file://${encodedPath}`;
    }

    return `file:///${encodedPath}`;
  } catch {
    return `file://${filePath.replace(/#/g, "%23").replace(/\?/g, "%3F")}`;
  }
}

async function fetchJson<T>(url: string, init?: RequestInit) {
  const response = await fetch(url, {
    headers: {
      "Content-Type": "application/json"
    },
    ...init
  });
  if (!response.ok) {
    const text = await response.text();
    let message = text || `Request failed with ${response.status}`;
    try {
      const parsed = JSON.parse(text) as { detail?: string };
      message = parsed.detail || message;
    } catch {
      // Fall back to raw response text.
    }
    throw new Error(message);
  }
  return (await response.json()) as T;
}

function sortTasks(tasks: TaskRecord[]) {
  return [...tasks].sort((a, b) => new Date(b.updatedAt).getTime() - new Date(a.updatedAt).getTime());
}

export default function App() {
  const [view, setView] = useState<View>("download");
  const [config, setConfig] = useState<AppConfig>(emptyConfig);
  const [backendReachable, setBackendReachable] = useState(false);
  const [backendStartup, setBackendStartup] = useState<BackendStartupState>(emptyBackendStartupState);
  const [shareInputs, setShareInputs] = useState<string[]>([""]);
  const [downloadLoading, setDownloadLoading] = useState(false);
  const [clearHistoryLoading, setClearHistoryLoading] = useState(false);
  const [tasks, setTasks] = useState<TaskRecord[]>([]);
  const [logs, setLogs] = useState<LogRecord[]>([]);
  const [models, setModels] = useState<ModelPackage[]>([]);
  const [serverInfo, setServerInfo] = useState<ServerInfo | null>(null);
  const [watermarkVideoPath, setWatermarkVideoPath] = useState("");
  const [watermarkOutputDirectory, setWatermarkOutputDirectory] = useState("");
  const [chosenMode, setChosenMode] = useState<WatermarkMode | null>(null);
  const [detectSubtitles, setDetectSubtitles] = useState(true);
  const subtitlesAvailable = models.some(model => model.id === "sttn_auto" && model.installed && model.version !== "mvp-sttn-ready");
  const mode = chosenMode ?? (subtitlesAvailable ? "subtitle" : "smart");
  const [region, setRegion] = useState<WatermarkRegion | null>(null);
  const [dragStart, setDragStart] = useState<{ x: number; y: number } | null>(null);
  const [draftRect, setDraftRect] = useState<WatermarkRegion | null>(null);
  const [notice, showNotice] = useState<{ text: string } | null>(null);
  const setNotice = useCallback((text: string) => showNotice({ text }), []);
  const clearDialog = useRef<HTMLDialogElement>(null);
  const [lanBusy, setLanBusy] = useState(false);
  const [videoDuration, setVideoDuration] = useState(0);
  const [videoCurrentTime, setVideoCurrentTime] = useState(0);
  const [isVideoPlaying, setIsVideoPlaying] = useState(false);
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const videoStageRef = useRef<HTMLDivElement | null>(null);
  const [videoDisplayRect, setVideoDisplayRect] = useState<{ width: number; height: number } | null>(null);

  const backendUrl = config.backendUrl || emptyConfig.backendUrl;
  const backendOnline = backendReachable || backendStartup.phase === "online";
  useEffect(() => {
    if (!notice) return;
    const timer = window.setTimeout(() => showNotice(null), 6000);
    return () => window.clearTimeout(timer);
  }, [notice]);

  const refreshTasks = useCallback(async () => {
    if (!backendUrl) {
      return;
    }
    try {
      const data = await fetchJson<TaskRecord[]>(`${backendUrl}/api/tasks`);
      setTasks(sortTasks(data));
      setBackendReachable(true);
    } catch {
      setBackendReachable(false);
    }
  }, [backendUrl]);

  const refreshModels = useCallback(async () => {
    if (!backendUrl) {
      return;
    }
    try {
      const data = await fetchJson<ModelPackage[]>(`${backendUrl}/api/models`);
      setModels(data);
    } catch {
      setNotice("模型状态读取失败，请确认后端已启动。");
    }
  }, [backendUrl, setNotice]);

  const refreshLogs = useCallback(async () => {
    if (!backendUrl) {
      return;
    }
    try {
      const data = await fetchJson<LogRecord[]>(`${backendUrl}/api/logs`);
      setLogs(data);
    } catch {
      setNotice("日志读取失败，请确认后端已启动。");
    }
  }, [backendUrl, setNotice]);

  const refreshServerInfo = useCallback(async () => {
    if (!backendUrl) {
      return;
    }
    try {
      const data = await fetchJson<ServerInfo>(`${backendUrl}/api/server-info`);
      setServerInfo(data);
    } catch {
      setNotice("服务地址读取失败，请确认后端已启动。");
    }
  }, [backendUrl, setNotice]);

  useTaskEvents(
    backendUrl,
    useCallback((task: TaskRecord) => {
      setTasks((current) => {
        const next = current.filter((item) => item.id !== task.id);
        next.push(task);
        return sortTasks(next);
      });
    }, []),
    useCallback((log: LogRecord) => {
      setLogs((current) => [log, ...current].slice(0, 40));
    }, []),
    useCallback((online: boolean) => {
      setBackendReachable(online);
    }, [])
  );

  useEffect(() => {
    window.cliplab.getAppConfig().then((storedConfig) => {
      setConfig(storedConfig);
    });
  }, []);

  useEffect(() => {
    let disposed = false;

    window.cliplab.getBackendStartupState().then((state) => {
      if (!disposed) {
        setBackendStartup(state);
      }
    });

    const unsubscribe = window.cliplab.subscribeBackendStartup((state) => {
      if (!disposed) {
        setBackendStartup(state);
      }
    });

    return () => {
      disposed = true;
      unsubscribe();
    };
  }, []);

  useEffect(() => {
    if (!backendOnline) {
      return;
    }

    void refreshTasks();
    void refreshModels();
    void refreshLogs();
    void refreshServerInfo();
  }, [backendOnline, refreshLogs, refreshModels, refreshServerInfo, refreshTasks]);

  const onPickDownloadOutputDir = async () => {
    const picked = await window.cliplab.pickDirectory();
    if (!picked) {
      return "";
    }
    const nextConfig = { downloadOutputDirectory: picked };
    try {
      const saved = await window.cliplab.setAppConfig(nextConfig);
      setConfig(saved);
      setNotice(`下载目录已更新为 ${picked}`);
      return picked;
    } catch (error) {
      setNotice((error as Error).message);
      return "";
    }
  };

  const ensureDownloadOutputDirectory = async () => {
    if (config.downloadOutputDirectory.trim()) {
      return config.downloadOutputDirectory.trim();
    }
    setNotice("链接下载必须先选择输出目录。");
    return await onPickDownloadOutputDir();
  };

  const onDownloadAll = async () => {
    const nonEmptyInputs = shareInputs.map((item) => item.trim()).filter(Boolean);
    if (nonEmptyInputs.length === 0) {
      setNotice("请先输入至少一条分享文案或链接。");
      document.getElementById("link-0")?.focus();
      return;
    }

    const outputDirectory = await ensureDownloadOutputDirectory();
    if (!outputDirectory) {
      return;
    }

    setDownloadLoading(true);
    try {
      const response = await window.cliplab.submitDownloads({ shareUrls: nonEmptyInputs, outputDirectory });
      if (response.tasks.length > 0) {
        // The SSE stream can report a task before the HTTP response arrives.
        setTasks(current => {
          const received = new Set(current.map(task => task.id));
          return sortTasks([...current, ...response.tasks.filter(task => !received.has(task.id))]);
        });
        setView("tasks");
      }
      const skippedCount = shareInputs.length - nonEmptyInputs.length;
      const summary = [`已创建 ${response.tasks.length} 个下载任务`];
      if (response.failed.length) summary.push(`${response.failed.length} 个失败（${response.failed[0].error}）`);
      if (skippedCount) summary.push(`已跳过 ${skippedCount} 个空输入`);
      setNotice(summary.join("，"));
    } catch (error) {
      setNotice((error as Error).message);
    } finally {
      setDownloadLoading(false);
    }
  };

  const onCookieChange = (field: CookieKey, value: string) => {
    setConfig((current) => ({ ...current, [field]: value }));
    void window.cliplab.setAppConfig({ [field]: value }).catch(() => {
      setNotice("Cookie 自动保存失败，请点击保存下载设置重试。");
    });
  };

  const toggleLan = async (enabled: boolean) => {
    try {
      setLanBusy(true);
      const saved = await window.cliplab.setAppConfig({ lanEnabled: enabled });
      setConfig(saved);
      setNotice(saved.lanAddress ? "局域网访问已开启。" : enabled ? "局域网未启动，请检查网络连接。" : "局域网访问已关闭。");
    } catch (error) {
      const message = (error as Error).message;
      setNotice(message.includes("EADDRINUSE")
        ? "局域网端口 8765 已被占用，请退出其他版本的 ClipLab 后重试。"
        : "局域网设置失败。" + message);
    } finally {
      setLanBusy(false);
    }
  };

  const onSaveConfig = async () => {
    try {
      const saved = await window.cliplab.setAppConfig(
        Object.fromEntries(platforms.map(id => [cookieKey(id), config[cookieKey(id)] || ""]))
      );
      setConfig(saved);
      setNotice("下载设置已保存。");
    } catch (error) {
      setNotice((error as Error).message);
    }
  };

  const onPickVideo = async () => {
    const picked = await window.cliplab.pickVideoFile();
    if (!picked) {
      return;
    }
    setWatermarkVideoPath(picked);
    setRegion(null);
    setDraftRect(null);
    setVideoCurrentTime(0);
    setVideoDuration(0);
    setIsVideoPlaying(false);
  };

  const onPickWatermarkOutputDir = async () => {
    const picked = await window.cliplab.pickDirectory();
    if (!picked) {
      return;
    }
    setWatermarkOutputDirectory(picked);
    setNotice(`去水印输出目录已设置到 ${picked}`);
  };

  const onOpenFolder = async (targetPath: string) => {
    try {
      await window.cliplab.openFolder(targetPath);
    } catch (error) {
      setNotice((error as Error).message);
    }
  };

  const onCreateWatermarkTask = async () => {
    if (!watermarkVideoPath || !region) {
      setNotice("请先选择视频并框选去水印区域。");
      return;
    }
    try {
      const task = await fetchJson<TaskRecord>(`${backendUrl}/api/tasks/remove-watermark`, {
        method: "POST",
        body: JSON.stringify({
          inputPath: watermarkVideoPath,
          outputDirectory: watermarkOutputDirectory,
          region,
          maskMode: mode === "subtitle" && !detectSubtitles ? "subtitle_all" : mode,
          algorithm: "sttn_auto"
        })
      });
      setTasks((current) => {
        const next = current.filter((item) => item.id !== task.id);
        next.push(task);
        return sortTasks(next);
      });
      setView("tasks");
      setNotice(mode === "subtitle" ? "去字幕任务已创建。" : "去水印任务已创建。");
      refreshTasks();
    } catch (error) {
      setNotice((error as Error).message);
    }
  };

  const onClearHistory = async () => {
    setClearHistoryLoading(true);
    try {
      const response = await fetchJson<ClearHistoryResponse>(`${backendUrl}/api/history/clear`, {
        method: "POST"
      });
      await Promise.all([refreshTasks(), refreshLogs()]);
      setNotice(`已清除 ${response.clearedTasks} 条历史任务，清空 ${response.clearedLogs} 条日志。`);
    } catch (error) {
      setNotice((error as Error).message);
    } finally {
      setClearHistoryLoading(false);
    }
  };

  const onDownloadModel = async (modelId: string) => {
    try {
      await fetchJson(`${backendUrl}/api/models/download`, {
        method: "POST",
        body: JSON.stringify({ modelId })
      });
      setNotice(`${modelId} 下载完成。`);
    } catch (error) {
      setNotice((error as Error).message);
    } finally {
      await refreshModels();
    }
  };

  const onOverlayPointerDown = (event: PointerEvent<HTMLDivElement>) => {
    if (!event.isPrimary || event.button !== 0) return;
    videoRef.current?.pause();
    setIsVideoPlaying(false);
    event.currentTarget.setPointerCapture(event.pointerId);
    const rect = event.currentTarget.getBoundingClientRect();
    const startX = Math.max(0, Math.min(1, (event.clientX - rect.left) / rect.width));
    const startY = Math.max(0, Math.min(1, (event.clientY - rect.top) / rect.height));
    setDragStart({ x: startX, y: startY });
    setDraftRect({ x: startX, y: startY, width: 0, height: 0 });
  };

  const pointerRegion = (event: PointerEvent<HTMLDivElement>) => {
    if (!dragStart) return null;
    const rect = event.currentTarget.getBoundingClientRect();
    const currentX = Math.max(0, Math.min(1, (event.clientX - rect.left) / rect.width));
    const currentY = Math.max(0, Math.min(1, (event.clientY - rect.top) / rect.height));
    return {
      x: Math.min(dragStart.x, currentX),
      y: Math.min(dragStart.y, currentY),
      width: Math.abs(currentX - dragStart.x),
      height: Math.abs(currentY - dragStart.y)
    };
  };

  const onOverlayPointerUp = (event: PointerEvent<HTMLDivElement>) => {
    if (event.currentTarget.hasPointerCapture(event.pointerId)) {
      event.currentTarget.releasePointerCapture(event.pointerId);
    }
    const selected = pointerRegion(event);
    if (selected && selected.width > 0.01 && selected.height > 0.01) {
      setRegion(selected);
    }
    setDragStart(null);
    setDraftRect(null);
  };

  const toggleVideoPlayback = async () => {
    if (!videoRef.current) {
      return;
    }
    if (videoRef.current.paused) {
      try {
        await videoRef.current.play();
      } catch {
        setNotice("无法播放预览，请检查视频格式。");
      }
    } else {
      videoRef.current.pause();
      setIsVideoPlaying(false);
    }
  };

  const seekVideo = (seconds: number) => {
    if (!videoRef.current) {
      return;
    }
    const nextTime = Math.max(0, Math.min(videoDuration || 0, videoRef.current.currentTime + seconds));
    videoRef.current.currentTime = nextTime;
    setVideoCurrentTime(nextTime);
  };

  const onTimelineChange = (value: number) => {
    if (!videoRef.current) {
      return;
    }
    videoRef.current.currentTime = value;
    setVideoCurrentTime(value);
  };

  const updateVideoDisplayRect = useCallback(() => {
    const stage = videoStageRef.current;
    const video = videoRef.current;
    if (!stage || !video) {
      setVideoDisplayRect(null);
      return;
    }

    const sourceWidth = video.videoWidth;
    const sourceHeight = video.videoHeight;
    if (!sourceWidth || !sourceHeight) {
      setVideoDisplayRect(null);
      return;
    }

    const stageWidth = stage.clientWidth;
    const stageHeight = stage.clientHeight;
    if (!stageWidth || !stageHeight) {
      setVideoDisplayRect(null);
      return;
    }

    const scale = Math.min(stageWidth / sourceWidth, stageHeight / sourceHeight);
    setVideoDisplayRect({
      width: Math.max(1, Math.floor(sourceWidth * scale)),
      height: Math.max(1, Math.floor(sourceHeight * scale))
    });
  }, []);

  useEffect(() => {
    const handleResize = () => updateVideoDisplayRect();
    window.addEventListener("resize", handleResize);
    return () => window.removeEventListener("resize", handleResize);
  }, [updateVideoDisplayRect]);

  useEffect(() => {
    const stage = videoStageRef.current;
    if (!stage) {
      return;
    }

    const resizeObserver = new ResizeObserver(() => {
      updateVideoDisplayRect();
    });
    resizeObserver.observe(stage);

    return () => {
      resizeObserver.disconnect();
    };
  }, [updateVideoDisplayRect, watermarkVideoPath, view]);

  useEffect(() => {
    updateVideoDisplayRect();
  }, [updateVideoDisplayRect, watermarkVideoPath, view]);

  const latestWatermarkTask = useMemo(
    () => tasks.find(task => task.type === "remove_watermark" && task.status === "succeeded" && !!task.outputPath),
    [tasks]
  );
  const watermarkVideoUrl = useMemo(() => toSafeFileUrl(watermarkVideoPath), [watermarkVideoPath]);
  const selection = draftRect ?? region;
  const activeCount = tasks.filter(isActive).length;

  return (
    <div className="app-shell">
      <Sidebar current={view} onSelect={setView} activeCount={activeCount}
        backendStartup={backendStartup} backendOnline={backendOnline} />
      <main className="content" key={view}>
        <header className="topbar">
          <div>
            <h2>{pages[view].label}</h2>
            <p>{pages[view].description}</p>
          </div>
          {view === "download" && (
            <button className="secondary-button" disabled={!config.downloadOutputDirectory} type="button"
              onClick={() => onOpenFolder(config.downloadOutputDirectory)}>
              <FolderOpen />打开下载目录
            </button>
          )}
          {view === "watermark" && latestWatermarkTask?.outputPath && (
            <button className="secondary-button" type="button" onClick={() => onOpenFolder(latestWatermarkTask.outputPath!)}>
              <FolderOpen />打开最近输出
            </button>
          )}
          {view === "tasks" && (
            <button className="secondary-button danger" type="button"
              disabled={clearHistoryLoading || (!logs.length && !tasks.some(task => !isActive(task)))}
              onClick={() => clearDialog.current?.showModal()}>
              <Trash2 />{clearHistoryLoading ? "清理中…" : "清除记录"}
            </button>
          )}
        </header>

        {view === "download" && (
          <div className="download-grid">
            <DownloadPanel inputs={shareInputs} setInputs={setShareInputs} directory={config.downloadOutputDirectory}
              busy={downloadLoading} onPickDirectory={onPickDownloadOutputDir} onDownload={onDownloadAll} onNotice={setNotice} />
            <div className="download-side">
              <RecentTasks tasks={tasks} onViewAll={() => setView("tasks")} onOpenFolder={onOpenFolder} />
              <DownloadTips onSettings={() => setView("settings")} />
            </div>
          </div>
        )}

        {view === "watermark" && (
          <div className="watermark-grid">
            <section className="panel preview-panel">
              <div className="section-header">
                <h3><ScanLine />视频预览</h3>
                {watermarkVideoPath && (
                  <button className="text-button" type="button" disabled={!selection} onClick={() => {
                    setRegion(null);
                    setDraftRect(null);
                  }}>
                    <X size={16} />清除框选
                  </button>
                )}
              </div>
              <div className="video-stage" ref={videoStageRef}>
                {watermarkVideoPath ? (
                  <div
                    className="video-frame"
                    style={
                      videoDisplayRect
                        ? {
                            width: `${videoDisplayRect.width}px`,
                            height: `${videoDisplayRect.height}px`
                          }
                        : undefined
                    }
                  >
                    <video
                      key={watermarkVideoPath}
                      ref={videoRef}
                      src={watermarkVideoUrl}
                      className="video-preview"
                      preload="metadata"
                      onLoadedMetadata={(event) => {
                        setVideoDuration(event.currentTarget.duration || 0);
                        setVideoCurrentTime(event.currentTarget.currentTime || 0);
                        updateVideoDisplayRect();
                      }}
                      onTimeUpdate={(event) => {
                        setVideoCurrentTime(event.currentTarget.currentTime || 0);
                      }}
                      onPlay={() => setIsVideoPlaying(true)}
                      onPause={() => setIsVideoPlaying(false)}
                      onError={() => {
                        setIsVideoPlaying(false);
                        setVideoDisplayRect(null);
                        setNotice("视频预览加载失败，请检查文件路径或格式是否受支持。");
                      }}
                    />
                    <div
                      className="selection-surface"
                      onPointerDown={onOverlayPointerDown}
                      onPointerMove={event => {
                        if (event.isPrimary && dragStart) setDraftRect(pointerRegion(event));
                      }}
                      onPointerUp={onOverlayPointerUp}
                      onPointerCancel={() => { setDragStart(null); setDraftRect(null); }}
                    >
                      {selection && (
                        <div
                          className="selection-rect"
                          style={{
                            left: `${selection.x * 100}%`,
                            top: `${selection.y * 100}%`,
                            width: `${selection.width * 100}%`,
                            height: `${selection.height * 100}%`
                          }}
                        />
                      )}
                    </div>
                  </div>
                ) : (
                  <button type="button" className="empty-stage" onClick={onPickVideo}>
                    <span><Plus size={26} /></span>
                    <strong>选择本地视频</strong>
                    <small>MP4 · MOV · MKV · AVI · WebM</small>
                  </button>
                )}
              </div>
              {watermarkVideoPath && (
                <div className="video-controls">
                  <div className="timeline">
                    <span>{videoCurrentTime.toFixed(1)}s</span>
                    <input type="range" min={0} max={videoDuration || 0} step={0.1} aria-label="预览进度"
                      value={Math.min(videoCurrentTime, videoDuration || 0)}
                      onChange={event => onTimelineChange(Number(event.target.value))} />
                    <span>{videoDuration.toFixed(1)}s</span>
                  </div>
                  <div className="actions">
                    <button type="button" className="text-button" onClick={() => seekVideo(-2)}>
                      <RotateCcw size={16} />后退 2 秒
                    </button>
                    <button className="primary-button" type="button" onClick={toggleVideoPlayback}>
                      {isVideoPlaying ? <Pause /> : <Play />}{isVideoPlaying ? "暂停预览" : "播放预览"}
                    </button>
                    <button type="button" className="text-button" onClick={() => seekVideo(2)}>
                      前进 2 秒<RotateCw size={16} />
                    </button>
                  </div>
                </div>
              )}
            </section>
            <section className="panel watermark-options">
              <h3><Eraser />处理设置</h3>
              <div className="watermark-controls">
                <div className="option-block">
                  <div className="repair-modes" role="group" aria-label="处理方式">
                    {([["subtitle", "AI 去字幕"], ["smart", "文字水印"], ["box", "整框修复"]] as const).map(([id, label]) => (
                      <button key={id} type="button" aria-pressed={mode === id} onClick={() => setChosenMode(id)}
                        disabled={id === "subtitle" && !subtitlesAvailable}
                        title={id === "subtitle" && !subtitlesAvailable ? "未找到 STTN 模型，请查看设置" : undefined}>
                        {label}
                      </button>
                    ))}
                  </div>
                  {mode === "subtitle" ? (
                    <>
                      <p>框住最长一行字幕和描边，使用本机 STTN 修复。</p>
                      <label className="subtitle-filter">
                        <input type="checkbox" checked={detectSubtitles}
                          onChange={event => setDetectSubtitles(event.currentTarget.checked)} />
                        仅修复有字幕的画面
                      </label>
                      {!detectSubtitles && <p>将逐帧处理整个选区，适合漏检的浅色或特殊字体。</p>}
                    </>
                  ) : mode === "smart" ? (
                    <p>框住小范围文字或角标，优先从相邻画面补回背景。</p>
                  ) : (
                    <p>适合小图标。请紧贴轮廓框选，选区过大会出现模糊。</p>
                  )}
                </div>
                <div className="option-block">
                  <div className="section-header">
                    <h4><FileVideo />源视频</h4>
                    <button className="text-button" onClick={onPickVideo} type="button">{watermarkVideoPath ? "重新选择" : "选择视频"}</button>
                  </div>
                  <p className="truncate" title={watermarkVideoPath}>{watermarkVideoPath.split(/[\\/]/).pop() || "尚未选择视频"}</p>
                </div>
                <div className="option-block">
                  <div className="section-header">
                    <h4><ScanLine />{mode === "subtitle" ? "字幕区域" : "水印区域"}</h4>
                    {mode === "subtitle" && watermarkVideoPath ? (
                      <button className="text-button" type="button" onClick={() => {
                        videoRef.current?.pause();
                        setRegion({ x: 0.05, y: 0.8, width: 0.9, height: 0.2 });
                      }}>框选底部</button>
                    ) : <small>{selection ? "已框选" : "未框选"}</small>}
                  </div>
                  {selection ? (
                    <dl className="region">
                      {([["左侧", selection.x], ["顶部", selection.y], ["宽度", selection.width], ["高度", selection.height]] as const)
                        .map(([label, value]) => (
                          <div key={label}><dt>{label}</dt><dd>{(value * 100).toFixed(1)}%</dd></div>
                        ))}
                    </dl>
                  ) : <p>在预览画面上拖动鼠标进行框选。</p>}
                </div>
                <div className="option-block">
                  <div className="section-header">
                    <h4><Folder />输出目录</h4>
                    <button className="text-button" onClick={onPickWatermarkOutputDir} type="button">更改目录</button>
                  </div>
                  <p className="truncate" title={watermarkOutputDirectory}>{watermarkOutputDirectory || "与原视频保存在同一目录"}</p>
                  {watermarkOutputDirectory && (
                    <button className="text-button" type="button" onClick={() => setWatermarkOutputDirectory("")}>使用原目录</button>
                  )}
                </div>
              </div>
              <footer>
                <p>新文件添加 <code>_no_watermark</code> 后缀，保留原片。</p>
                <button className="primary-button" disabled={!region || !watermarkVideoPath || (mode === "subtitle" && !subtitlesAvailable)} onClick={onCreateWatermarkTask} type="button">
                  <Eraser />{mode === "subtitle" ? "开始去字幕" : "创建去水印任务"}
                </button>
              </footer>
            </section>
          </div>
        )}

        {view === "tasks" && (
          <div className="tasks-grid">
            <section className="panel tasks-panel">
              <div className="section-header">
                <h3><ListChecks />任务队列</h3>
                <button className="icon-button" onClick={refreshTasks} type="button" aria-label="刷新任务" title="刷新任务">
                  <RefreshCw size={16} />
                </button>
              </div>
              <TaskList tasks={tasks} onOpenFolder={onOpenFolder} />
            </section>
            <section className="panel logs-panel">
              <div className="section-header">
                <h3><ScrollText />运行日志</h3>
                <button className="icon-button" onClick={refreshLogs} type="button" aria-label="刷新日志" title="刷新日志">
                  <RefreshCw size={16} />
                </button>
              </div>
              <LogPanel logs={logs} />
            </section>
            <dialog ref={clearDialog} aria-labelledby="clear-title">
              <h3 id="clear-title"><CircleAlert />清除历史记录？</h3>
              <p>将删除已结束的任务和全部日志。正在进行的任务与本地文件会保留。</p>
              <form method="dialog" className="actions">
                <button className="secondary-button" type="submit" autoFocus>取消</button>
                <button className="primary-button destructive" type="submit" onClick={onClearHistory}>确认清除</button>
              </form>
            </dialog>
          </div>
        )}

        {view === "settings" && (
          <SettingsPanel config={config} models={models} online={backendOnline} managed={backendStartup.managed}
            serverInfo={serverInfo} lanBusy={lanBusy} onToggleLan={toggleLan} onPickDirectory={onPickDownloadOutputDir}
            onCookieChange={onCookieChange} onSave={onSaveConfig} onRefreshModels={refreshModels} onDownloadModel={onDownloadModel}
            onNotice={setNotice} />
        )}
      </main>
      {notice && (
        <div className="notice" role="status">
          <Info size={17} />
          <span>{notice.text}</span>
          <button className="icon-button" type="button" aria-label="关闭提示" onClick={() => showNotice(null)}><X size={16} /></button>
        </div>
      )}
    </div>
  );
}
