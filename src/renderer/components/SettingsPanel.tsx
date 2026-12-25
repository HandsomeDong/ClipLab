import { useState } from "react";
import { Box, Check, Download, Eye, EyeOff, Folder, KeyRound, LoaderCircle, RefreshCw, Save, Smartphone } from "lucide-react";
import type { AppConfig, ModelPackage, ServerInfo } from "../../shared/types";

type CookieKey = "douyinCookie" | "kuaishouCookie";

interface SettingsProps {
  config: AppConfig;
  models: ModelPackage[];
  online: boolean;
  managed: boolean;
  serverInfo: ServerInfo | null;
  lanBusy: boolean;
  onToggleLan: (enabled: boolean) => void;
  onPickDirectory: () => void;
  onCookieChange: (key: CookieKey, value: string) => void;
  onSave: () => void;
  onRefreshModels: () => void;
  onDownloadModel: (modelId: string) => Promise<void>;
}

function CookieField({ name, value, onChange }: { name: string; value: string; onChange: (value: string) => void }) {
  const [visible, setVisible] = useState(false);
  const id = `cookie-${name}`;
  return (
    <div className="cookie-field">
      <div className="section-header">
        <label htmlFor={id}>{name} Cookie</label>
        <button type="button" className="icon-button" aria-label={`${visible ? "隐藏" : "显示"}${name} Cookie`}
          onClick={() => setVisible(!visible)}>
          {visible ? <EyeOff size={16} /> : <Eye size={16} />}
        </button>
      </div>
      <textarea id={id} rows={2} value={value} onChange={event => onChange(event.target.value)}
        className={visible ? "" : "masked"} spellCheck={false} autoComplete="off" placeholder={`粘贴${name} Cookie（可选）`} />
    </div>
  );
}

const modelStates = { idle: "未下载", downloading: "下载中", failed: "下载失败", ready: "已就绪" };

export function SettingsPanel({
  config, models, online, managed, serverInfo, lanBusy, onToggleLan, onPickDirectory,
  onCookieChange, onSave, onRefreshModels, onDownloadModel
}: SettingsProps) {
  const [pending, setPending] = useState<string[]>([]);
  const download = async (id: string) => {
    setPending(current => [...current, id]);
    try {
      await onDownloadModel(id);
    } finally {
      setPending(current => current.filter(item => item !== id));
    }
  };

  return (
    <div className="settings-grid">
      <div className="settings-column">
        <section className="panel settings-panel">
          <h3><Folder />下载设置</h3>
          <div className="setting-field">
            <span>下载目录</span>
            <div className="directory-field">
              <span className="truncate" title={config.downloadOutputDirectory}>{config.downloadOutputDirectory || "未设置"}</span>
              <button className="text-button" onClick={onPickDirectory} type="button">更改目录</button>
            </div>
          </div>
          <div className="setting-field"><span>后端地址</span><code>{config.backendUrl}</code></div>
        </section>
        <section className="panel settings-panel">
          <h3><KeyRound />平台 Cookie</h3>
          <p>仅在解析失败时填写。输入内容会自动保存在本机。</p>
          <CookieField name="抖音" value={config.douyinCookie || ""} onChange={value => onCookieChange("douyinCookie", value)} />
          <CookieField name="快手" value={config.kuaishouCookie || ""} onChange={value => onCookieChange("kuaishouCookie", value)} />
          <button className="primary-button" onClick={onSave} type="button"><Save />保存下载设置</button>
        </section>
      </div>
      <div className="settings-column">
        <section className="panel settings-panel">
          <div className="section-header">
            <h3><Smartphone />手机提交</h3>
            {managed && (
              <label className="switch-label">
                允许局域网访问
                <input type="checkbox" role="switch" disabled={lanBusy} checked={!!config.lanAddress}
                  onChange={event => onToggleLan(event.target.checked)} />
              </label>
            )}
          </div>
          {managed ? (
            <>
              <p>开启后，同一子网内的设备可以向这台电脑提交下载任务。请仅在可信网络使用。</p>
              {config.lanEnabled && !config.lanAddress && <p className="error-text">连接未启动，请退出其他版本的 ClipLab 后重试。</p>}
              {config.lanAddress && (
                <>
                  <div className="setting-field"><span>手机浏览器打开</span><code>{config.lanAddress}/remote</code></div>
                  <div className="setting-field"><span>HTTP API</span><code>{config.lanAddress}/api/tasks/download</code></div>
                </>
              )}
            </>
          ) : (
            <>
              <p>当前使用外部后端。开发环境以 <code>npm run dev:lan</code> 启动后，可在可信局域网内尝试以下地址。</p>
              {serverInfo?.remoteWebUrls.map(url => <code key={url}>{url}</code>)}
            </>
          )}
        </section>
        <section className="panel settings-panel">
          <div className="section-header">
            <h3><Box />模型管理</h3>
            <button className="icon-button" type="button" onClick={onRefreshModels} aria-label="刷新模型" title="刷新模型">
              <RefreshCw size={16} />
            </button>
          </div>
          {models.length ? models.map(model => {
            const busy = pending.includes(model.id) || model.downloadStatus === "downloading";
            return (
              <article key={model.id} className="model-card">
                <div className="section-header">
                  <h4>{model.id}</h4>
                  <small>{(model.size / 1024 / 1024).toFixed(1)} MB</small>
                </div>
                <p>{model.description}</p>
                <div className="section-header">
                  {model.installed ? <span className="ready"><Check size={16} />已就绪</span> : (
                    <>
                      <small>{busy ? "下载中" : modelStates[model.downloadStatus]}</small>
                      <button className="secondary-button small" disabled={busy} onClick={() => download(model.id)} type="button">
                        {busy ? <LoaderCircle className="spin" /> : <Download />}{busy ? "下载中…" : "下载模型"}
                      </button>
                    </>
                  )}
                </div>
              </article>
            );
          }) : <p>{online ? "暂无模型，请稍后刷新。" : "后端就绪后会自动显示可用模型。"}</p>}
        </section>
      </div>
    </div>
  );
}
