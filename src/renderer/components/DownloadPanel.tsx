import { platforms, sites, firstShareLink } from "../../shared/platforms";
import { PlatformIcon } from "./PlatformIcon";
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

function platformLabel(value: string) {
  const found = firstShareLink(value);
  return found ? " · " + sites[found.platform].name : "";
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
          {platforms.map(id => <span key={id}><PlatformIcon id={id} />{id === "bilibili" ? "B 站" : sites[id].name}</span>)}
        </div>
      </div>
      <div className="input-list" ref={list}>
        {inputs.map((value, index) => (
          <div className="link-field" key={index}>
            <div className="section-header">
              <label htmlFor={`link-${index}`}>链接 {String(index + 1).padStart(2, "0")}{platformLabel(value)}</label>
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
              placeholder="粘贴视频、图文链接或整段分享文案…"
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
        <li><ListPlus /><span>每框粘贴一条分享文案，可混合提交不同平台的作品。</span></li>
        <li><FilePenLine /><span>图文按作品分文件夹，图片依次编号，有配套音频时另存。</span></li>
        <li><KeyRound /><span>解析失败时，可前往<button type="button" className="inline-link" onClick={onSettings}>设置</button>扫码登录或手动填写 Cookie。</span></li>
      </ul>
    </section>
  );
}
