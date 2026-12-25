import { useState } from "react";
import { Download, Eraser, ListChecks, Settings } from "lucide-react";
import { version } from "../../../package.json";
import type { BackendStartupState } from "../../shared/types";

export const pages = {
  download: { label: "链接下载", icon: Download, description: "粘贴分享文案或视频链接，批量保存到本地。" },
  watermark: { label: "去水印", icon: Eraser, description: "选择本地视频，在画面上拖动框选需要处理的区域。" },
  tasks: { label: "任务列表", icon: ListChecks, description: "跟踪下载和去水印进度，查看桌面端与手机提交的记录。" },
  settings: { label: "设置", icon: Settings, description: "管理下载目录、平台 Cookie、局域网访问和修复模型。" }
};

export type View = keyof typeof pages;

interface SidebarProps {
  current: View;
  onSelect: (view: View) => void;
  backendStartup: BackendStartupState;
  backendOnline: boolean;
  activeCount: number;
}

export function Sidebar({ current, onSelect, backendStartup, backendOnline, activeCount }: SidebarProps) {
  const [iconFailed, setIconFailed] = useState(false);
  const { phase, label, detail, progress } = backendStartup;
  const offline = phase === "error" || phase === "offline" || phase === "idle";
  const status = backendOnline ? "在线" : offline ? "离线" : "启动中";

  function navItem(id: View) {
    const { label, icon: Icon } = pages[id];
    return (
      <button
        type="button"
        className="nav-item"
        aria-current={current === id ? "page" : undefined}
        onClick={() => onSelect(id)}
      >
        <Icon size={20} />
        {label}
        {id === "tasks" && activeCount > 0 && (
          <span className="nav-count" aria-label={`${activeCount} 个任务处理中`}>{activeCount}</span>
        )}
      </button>
    );
  }

  return (
    <aside className="sidebar">
      <div className="brand">
        <div className="brand-mark" aria-hidden="true">
          {iconFailed ? "C" : <img src="./assets/icons/app-icon.png" alt="" onError={() => setIconFailed(true)} />}
        </div>
        <div>
          <h1>ClipLab</h1>
          <p>七里翔短视频创作工具</p>
        </div>
      </div>
      <nav aria-label="主导航">
        <span className="nav-label">工作区</span>
        {navItem("download")}
        {navItem("watermark")}
        {navItem("tasks")}
        <div className="nav-spacer" aria-hidden="true">
          <svg viewBox="0 0 220 132" fill="none" preserveAspectRatio="none">
            <defs>
              <linearGradient id="wave">
                <stop stopColor="#6777ff" /><stop offset="1" stopColor="#9983ff" />
              </linearGradient>
            </defs>
            {Array.from({ length: 15 }, (_, i) => (
              <path key={i} d={`M-10 ${26 + i * 6} C78 ${8 + i * 3} 113 ${185 - i * 7} 232 ${14 + i * 5}`} stroke="url(#wave)" />
            ))}
          </svg>
        </div>
        {navItem("settings")}
      </nav>
      <footer className="sidebar-footer">
        {!backendOnline && phase !== "idle" && (
          <div className="startup" role="status">
            <strong>{label}</strong>
            {!offline && <progress aria-label={label} max={100} value={progress} />}
            <p>{detail}</p>
          </div>
        )}
        <div className="service-row">
          <span className={backendOnline ? "online" : offline ? "offline" : "starting"}>后端{status}</span>
          <span>v{version}</span>
        </div>
      </footer>
    </aside>
  );
}
