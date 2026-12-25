import { useLayoutEffect, useRef, type Dispatch, type SetStateAction } from "react";
import {
  ArrowDownToLine, ClipboardPaste, FilePenLine, Folder, KeyRound, Lightbulb, Link2,
  ListPlus, LoaderCircle, Plus, Trash2, X
} from "lucide-react";

interface DownloadPanelProps {
  inputs: string[];
  setInputs: Dispatch<SetStateAction<string[]>>;
  directory: string;
  busy: boolean;
  onPickDirectory: () => void;
  onDownload: () => void;
  onNotice: (message: string) => void;
}

export function DownloadPanel({ inputs, setInputs, directory, busy, onPickDirectory, onDownload, onNotice }: DownloadPanelProps) {
  const list = useRef<HTMLDivElement>(null);
  const previousCount = useRef(inputs.length);
  const filled = inputs.filter(item => item.trim()).length;

  useLayoutEffect(() => {
    if (inputs.length > previousCount.current) {
      const field = list.current?.lastElementChild;
      field?.querySelector("textarea")?.focus({ preventScroll: true });
      field?.scrollIntoView({ block: "nearest" });
    }
    previousCount.current = inputs.length;
  }, [inputs.length]);

  const update = (index: number, value: string) => {
    setInputs(current => current.map((item, i) => i === index ? value : item));
  };

  const add = () => {
    setInputs(current => [...current, ""]);
  };

  const paste = async (index: number) => {
    try {
      const text = await window.cliplab.readClipboardText();
      if (!text.trim()) return onNotice("剪贴板里没有可用内容。");
      update(index, text);
      onNotice(`已粘贴到链接 ${index + 1}`);
    } catch (error) {
      onNotice((error as Error).message);
    }
  };

  return (
    <section className="panel download-panel">
      <div className="section-header">
        <h3><Link2 />批量下载</h3>
        <div className="platforms" aria-label="支持的平台">
          <span>
            <svg viewBox="0 0 20 20" aria-hidden="true">
              <rect width="20" height="20" rx="5" fill="#171922" />
              <defs><path id="note" d="M10 4h2.4c.2 2.1 1.4 3.3 3.6 3.4v2.5c-1.3-.1-2.5-.5-3.6-1.3v4.1a4.1 4.1 0 1 1-4.1-4.1v2.5a1.6 1.6 0 1 0 1.7 1.6Z" /></defs>
              <use href="#note" fill="#ff3967" />
              <use href="#note" x="-1" y="-1" fill="#29e7ea" />
              <use href="#note" x="-.5" y="-.5" fill="white" />
            </svg>抖音
          </span>
          <span>
            <svg viewBox="0 0 20 20" aria-hidden="true">
              <rect width="20" height="20" rx="5" fill="#ff590e" />
              <path d="M5 7.6h7a1.6 1.6 0 0 1 1.6 1.6v5A1.6 1.6 0 0 1 12 16H5a1.6 1.6 0 0 1-1.6-1.6V9.2A1.6 1.6 0 0 1 5 7.6Zm9.4 2 2.7-1.5v7.3l-2.7-1.5Z" fill="white"/>
              <circle cx="6.3" cy="5" r="1.85" fill="white" /><circle cx="11.5" cy="4.7" r="2.2" fill="white" />
              <circle cx="8.6" cy="11.8" r="2.1" stroke="#ff590e" strokeWidth="1.2" />
            </svg>快手
          </span>
        </div>
      </div>
      <div className="input-list" ref={list}>
        {inputs.map((value, index) => (
          <div className="link-field" key={index}>
            <div className="section-header">
              <label htmlFor={`link-${index}`}>链接 {String(index + 1).padStart(2, "0")}</label>
              <div className="actions">
                <button className="text-button" onClick={() => paste(index)} type="button">
                  <ClipboardPaste size={15} />粘贴
                </button>
                {inputs.length > 1 ? (
                  <button className="icon-button danger" type="button" aria-label={`删除链接 ${index + 1}`}
                    onClick={() => setInputs(current => current.filter((_, i) => i !== index))}>
                    <Trash2 size={15} />
                  </button>
                ) : value && (
                  <button className="icon-button" type="button" aria-label="清空输入" onClick={() => update(index, "")}>
                    <X size={16} />
                  </button>
                )}
              </div>
            </div>
            <textarea
              id={`link-${index}`}
              value={value}
              rows={inputs.length === 1 ? 4 : 2}
              spellCheck={false}
              placeholder="在这里粘贴抖音、快手视频链接或整段分享文案…"
              onChange={event => update(index, event.target.value)}
              onKeyDown={event => {
                if (event.key === "Enter" && (event.ctrlKey || event.metaKey) && !event.nativeEvent.isComposing) {
                  event.preventDefault();
                  if (!busy) onDownload();
                }
              }}
            />
          </div>
        ))}
      </div>
      <button className="add-link" type="button" onClick={add}><Plus size={17} />添加链接</button>
      <div className="directory">
        <span>保存位置</span>
        <div className="directory-field">
          <Folder size={18} />
          <span className="truncate" title={directory}>{directory || "请选择下载目录"}</span>
          <button className="text-button" type="button" onClick={onPickDirectory}>
            {directory ? "更改目录" : "选择目录"}
          </button>
        </div>
      </div>
      <footer className="download-footer">
        <span>已填写 <strong>{filled}</strong> 条链接</span>
        <button className="primary-button" disabled={busy} onClick={onDownload} type="button"
          title="Ctrl + Enter / ⌘ + Enter" aria-keyshortcuts="Control+Enter Meta+Enter">
          {busy ? <LoaderCircle className="spin" /> : <ArrowDownToLine />}
          {busy ? "正在提交…" : "开始下载"}
        </button>
      </footer>
    </section>
  );
}

export function DownloadTips({ onSettings }: { onSettings: () => void }) {
  return (
    <section className="panel tips">
      <h3><Lightbulb />下载提示</h3>
      <ul>
        <li><ListPlus /><span>每个输入框填写一条分享文案，可自动提取其中的视频链接。</span></li>
        <li><FilePenLine /><span>文件按作品标题命名，最多保留 10 个汉字，同名时自动编号。</span></li>
        <li><KeyRound /><span>解析失败时，可前往<button type="button" className="inline-link" onClick={onSettings}>设置</button>扫码登录或手动填写 Cookie。</span></li>
      </ul>
    </section>
  );
}
