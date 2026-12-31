import { useEffect, useRef, useState } from "react";
import {
  Box, Check, CircleAlert, Copy, Download, Eye, EyeOff, Folder, KeyRound, LoaderCircle,
  QrCode, RefreshCw, Save, ShieldCheck, Smartphone
} from "lucide-react";
import type { AppConfig, LoginPlatform, LoginStates, ModelPackage, ServerInfo } from "../../shared/types";

import { cookieKey, platforms as ids, sites, type CookieKey } from "../../shared/platforms";
import { PlatformIcon } from "./PlatformIcon";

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
  onNotice: (message: string) => void;
}

const platforms = ids.map(id => ({ id, key: cookieKey(id), label: sites[id].name }));

function PlatformLogins({ config, onCookieChange, onSave, onNotice }:
  Pick<SettingsProps, "config" | "onCookieChange" | "onSave" | "onNotice">) {
  const [states, setStates] = useState<LoginStates | null>(null);
  const [busy, setBusy] = useState<LoginPlatform | "copy" | null>(null);
  const [expanded, setExpanded] = useState<LoginPlatform | null>(null);
  const [visible, setVisible] = useState<LoginPlatform | null>(null);
  const [removing, setRemoving] = useState<typeof platforms[number] | null>(null);
  const confirm = useRef<HTMLDialogElement>(null);
  const pairing = useRef<HTMLDialogElement>(null);
  const [syncSite, setSyncSite] = useState<LoginPlatform>();
  const [syncError, setSyncError] = useState("");
  const refresh = () => window.cliplab.getLoginStates().then(setStates).catch(() =>
    onNotice("登录状态读取失败，请重新打开设置。"));

  useEffect(() => { void refresh(); }, []);
  const canCopy = (id: LoginPlatform) => states?.[id] === "saved"
    || (states?.[id] === "manual" && !!config[cookieKey(id)]?.trim());
  const copy = async (target: LoginPlatform | "all") => {
    if (busy) return;
    setBusy("copy");
    try {
      const { copied, skipped } = await window.cliplab.copyCookies(target);
      const message = !copied.length ? "没有可复制的 Cookie，剪贴板未更改。"
        : target === "all" ? `已复制 ${copied.length} 个平台的 Cookie，请到网页「平台登录」粘贴导入。`
        : sites[target].name + " Cookie 已复制，请粘贴到网页对应平台。";
      onNotice(message + (skipped.length ? "请检查" + skipped.map(id => sites[id].name).join("、") + "的登录或格式。" : ""));
    } catch {
      onNotice("复制失败，请保持窗口在前台并重试。");
    } finally {
      setBusy(null);
    }
  };
  const login = async (platform: LoginPlatform, label: string) => {
    setBusy(platform);
    setVisible(null);
    try {
      const result = await window.cliplab.login(platform);
      if (result === "saved") onNotice(label + "登录已加密保存，桌面下载时自动使用。");
      if (result === "cancelled") onNotice("已取消登录，原有设置未变。");
      if (result === "timeout") onNotice("登录超时，请重新打开扫码窗口。");
      if (result === "unavailable") onNotice("系统加密服务不可用，未保存扫码信息。你仍可手动填写。");
      if (result === "failed") onNotice("登录未能保存，请重试或手动填写 Cookie。");
    } catch {
      onNotice("无法打开登录窗口，请确认使用本机后端，或改用手动填写。");
    } finally {
      await refresh();
      setBusy(null);
    }
  };
  const remove = async () => {
    if (!removing) return;
    setBusy(removing.id);
    try {
      await window.cliplab.removeLogin(removing.id);
      onNotice(removing.label + "扫码信息已从本机移除。");
    } catch {
      onNotice("未能移除登录信息，请重试。");
    } finally {
      await refresh();
      setBusy(null);
    }
  };

  return (
    <section className="panel settings-panel login-panel">
      <div className="section-header login-heading">
        <h3><KeyRound />平台登录</h3>
        <button type="button" className="secondary-button small" disabled={!!busy || !ids.some(canCopy)}
          onClick={() => copy("all")}><Copy />复制所有 Cookie</button>
      </div>
      <p>扫码登录在本机加密保存，手填 Cookie 以明文保存。复制的内容可用于登录，仅粘贴到自己的 ClipLab 网页，用完请清理剪贴板和历史记录。</p>
      {platforms.map(platform => {
        const { id, label, key } = platform;
        const value = config[key] || "";
        const state = states?.[id] ?? "manual";
        const manual = state === "manual";
        const show = visible === id;
        const action = manual ? "扫码登录" : "重新扫码";
        return (
          <section className="cookie-field" key={id} aria-label={label + "登录设置"}>
            <div className="section-header">
              <h4><PlatformIcon id={id} />{label}
                {state === "saved" ? <small className="login-chip"><Check size={13} />已自动填写</small>
                  : manual && value.trim() ? <small className="login-chip manual">已手填</small> : null}
              </h4>
              <div className="actions">
                {canCopy(id) && <button type="button" className="text-button copy-cookie" disabled={!!busy}
                  aria-label={"复制" + label + " Cookie"} onClick={() => copy(id)}><Copy size={14} />复制 Cookie</button>}
                {manual && <button type="button" className="text-button" disabled={!!busy} aria-expanded={expanded === id}
                  aria-controls={"cookie-" + id} onClick={() => {
                    setVisible(null);
                    setExpanded(expanded === id ? null : id);
                  }}>{expanded === id ? "收起" : "手填 Cookie"}</button>}
                {manual && expanded === id && <button type="button" className="icon-button" disabled={!value || !!busy}
                  aria-label={`${show ? "隐藏" : "显示"}${label} Cookie`} aria-pressed={show}
                  onClick={() => setVisible(show ? null : id)}>
                  {show ? <EyeOff size={16} /> : <Eye size={16} />}
                </button>}
                <button type="button" className="secondary-button small scan-button" disabled={!!busy || !states}
                  aria-label={label + action} onClick={() => login(id, label)}>
                  {busy === id ? <LoaderCircle className="spin" /> : <QrCode />}
                  {busy === id ? "处理中…" : action}
                </button>
              </div>
            </div>
            {manual ? (
              <textarea hidden={expanded !== id} id={`cookie-${id}`} aria-label={label + " Cookie"} rows={2} value={value} disabled={!!busy}
                onChange={event => onCookieChange(key, event.target.value)} className={show ? "" : "masked"}
                spellCheck={false} autoComplete="off" placeholder={`手动粘贴${label} Cookie（可选）`} />
            ) : (
              <div className={`login-record ${state === "saved" ? "" : "inactive"}`}>
                {state === "saved" ? <ShieldCheck size={17} /> : <CircleAlert size={17} />}
                <span>{state === "saved" ? "本机已保存" :
                  state === "expired" ? "登录已过期，请重新扫码" : "无法读取登录，请重新扫码"}</span>
                {state === "saved" && <button type="button" className="text-button" disabled={!!busy}
                  onClick={() => { setSyncSite(id); setSyncError(""); pairing.current?.showModal(); }}>同步到网页</button>}
                <button className="text-button" disabled={!!busy} type="button" onClick={() => {
                  setRemoving(platform);
                  confirm.current?.showModal();
                }}>切换手填</button>
              </div>
            )}
          </section>
        );
      })}
      {(!states || ids.some(id => states[id] === "manual")) && (
        <button className="primary-button" disabled={!!busy} onClick={onSave} type="button"><Save />保存下载设置</button>
      )}
      <dialog ref={pairing} aria-labelledby="sync-login-title" className="sync-login"
        onCancel={e => { if (busy) e.preventDefault(); }} onClose={e => {
          e.currentTarget.querySelector("form")?.reset(); setSyncSite(undefined);
        }}>
        <h3 id="sync-login-title"><ShieldCheck />同步{syncSite && sites[syncSite].name}登录</h3>
        <p>打开 ClipLab 网页的「设置 → 平台登录」，选择对应平台的「客户端同步」。只使用自己设备生成的配对码。</p>
        <form autoComplete="off" onSubmit={async e => {
          e.preventDefault();
          if (busy || !syncSite) return;
          const form = new FormData(e.currentTarget);
          setBusy(syncSite); setSyncError("");
          try {
            const saved = await window.cliplab.syncLogin(syncSite, String(form.get("address")).trim(), String(form.get("code")).trim());
            if (saved) {
              pairing.current?.close();
              onNotice(sites[syncSite].name + "已验证并同步，网页端可直接使用。");
            }
          } catch (err) {
            setSyncError((err as Error).message.replace(/^.*?Error: /, ""));
          } finally { setBusy(null); }
        }}>
          <label>网页接收地址<input required name="address" type="url" autoComplete="off" placeholder="http://127.0.0.1:9999" /></label>
          <label>一次性配对码<input required name="code" type="password" maxLength={140} autoComplete="off" placeholder="粘贴网页或群晖生成的配对码" /></label>
          {syncError && <p role="alert">{syncError}</p>}
          <div className="actions">
            <button type="button" className="secondary-button" disabled={!!busy} onClick={() => pairing.current?.close()}>取消</button>
            <button type="submit" className="primary-button" disabled={!!busy}>{busy ? "正在验证…" : "确认接收地址"}</button>
          </div>
        </form>
      </dialog>
      <dialog ref={confirm} aria-labelledby="remove-login-title">
        <h3 id="remove-login-title"><CircleAlert />移除{removing?.label}扫码登录？</h3>
        <p>仅移除 ClipLab 在本机保存的扫码信息。{removing && config[removing.key]?.trim()
          ? "之前手填的 Cookie 会重新生效。" : "之后可手动填写 Cookie，留空则不使用登录信息。"}</p>
        <form method="dialog" className="actions">
          <button type="submit" className="secondary-button" autoFocus>取消</button>
          <button type="submit" className="primary-button destructive" onClick={remove}>移除并切换</button>
        </form>
      </dialog>
    </section>
  );
}

const modelStates = { idle: "未下载", downloading: "下载中", failed: "下载失败", ready: "已就绪" };

export function SettingsPanel({
  config, models, online, managed, serverInfo, lanBusy, onToggleLan, onPickDirectory,
  onCookieChange, onSave, onRefreshModels, onDownloadModel, onNotice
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
        <PlatformLogins config={config} onCookieChange={onCookieChange} onSave={onSave} onNotice={onNotice} />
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
                  <h4>{model.id === "sttn_auto" ? "STTN · AI 去字幕" :
                    model.id === "opencv_motion" ? "内置画面修复" : model.id}</h4>
                  {model.size > 0 && <small>{(model.size / 1024 / 1024).toFixed(1)} MiB</small>}
                </div>
                <p>{model.description}</p>
                <div className="section-header">
                  {model.installed ? <span className="ready"><Check size={16} />已就绪</span> :
                    !model.canDownload ? <small>当前环境不可用</small> : (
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
