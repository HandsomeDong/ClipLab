import { useCallback, useEffect, useRef, useState } from "react";
import { ArrowLeft, Check, CircleCheck, Delete, ExternalLink, Hand, Keyboard, LoaderCircle, MousePointer2, RotateCw, X, ZoomIn, ZoomOut } from "lucide-react";
import { sites, type LoginPlatform } from "../../src/shared/platforms";
import { PlatformIcon } from "../../src/renderer/components/PlatformIcon";
import { api, ApiError, localTest } from "./api";
import LoginPage, { type PointerInput } from "./LoginPage";

type Phase = "loading" | "waiting" | "scanned" | "expired" | "interrupted" | "challenge" | "sms" | "verification" | "manual";
type WindowResponse = {
  state: "live" | "checking" | "verified" | "unavailable" | "waiting" | "scanned" | "expired";
  qr?: string; phase?: Phase; expanded?: boolean; ok?: boolean;
  frame?: string; host?: string; remaining: number; popup?: boolean; restricted?: boolean;
};
type Props = { platform: LoginPlatform; close: (saved: boolean) => void };
type Command = "open" | "reload" | "view" | "check" | "save" | "cancel" | "back" | "expand" | "compact";

export function newWindow() {
  const bytes = crypto.getRandomValues(new Uint8Array(24));
  return Array.from(bytes, x => x.toString(16).padStart(2, "0")).join("");
}

export default function OfficialWindow({ platform, close }: Props) {
  const site = sites[platform];
  const bili = platform === "bilibili";
  const compact = platform === "douyin" || platform === "kuaishou";
  const endpoint = bili ? "settings/bili-qr" : "settings/login/" + platform;
  const dialog = useRef<HTMLDialogElement>(null);
  const viewport = useRef<HTMLDivElement>(null);
  const pad = useRef<HTMLDivElement>(null);
  const keyQueue = useRef(Promise.resolve());
  const keyboardVersion = useRef(0);
  const id = useRef("");
  const active = useRef(false);
  const pending = useRef(false);
  const version = useRef(0);
  const refresh = useRef<() => void>(() => {});
  const [frame, setFrame] = useState<WindowResponse>();
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [zoom, setZoom] = useState(1);
  const [pan, setPan] = useState(false);
  const [keyboard, setKeyboard] = useState(false);
  const [busy, setBusy] = useState("");
  const [retry, setRetry] = useState(0);
  const verified = frame?.state === "verified";
  const step = frame?.phase || frame?.state;
  const expired = step === "expired" || step === "interrupted";
  const showPage = !!frame?.frame && !verified && !error;
  const command = useCallback((action: Command, key: string) =>
    api<WindowResponse>(endpoint, { action, window: key, compact }, 45000), [endpoint, compact]);

  useEffect(() => {
    const element = dialog.current!;
    element.showModal();
    return () => element.close();
  }, []);

  useEffect(() => {
    const key = newWindow();
    id.current = key;
    let timer: number;
    let disposed = false;
    let opening = true;
    let polling = false;
    let again = false;
    let failures = 0;
    active.current = false;
    setError(""); setNotice(""); setFrame(undefined); setZoom(1); setPan(false); setKeyboard(false);
    function schedule(delay: number) {
      if (disposed) return;
      window.clearTimeout(timer);
      timer = window.setTimeout(poll, delay);
    }
    async function poll() {
      if (disposed || polling) return;
      if (pending.current || (!opening && document.hidden)) { schedule(500); return; }
      polling = true;
      again = false;
      const generation = version.current;
      let delay = bili ? 2100 : 1400;
      try {
        const result = await command(opening ? "open" : "view", key);
        if (disposed) {
          if (opening) void command("cancel", key).catch(() => {});
          return;
        }
        opening = false;
        if (generation === version.current) {
          if (failures || result.state === "verified") setNotice("");
          setFrame(result);
          if (result.state === "expired") return;
          if (result.state === "verified") delay = 15000;
        }
        failures = 0;
      } catch (e) {
        if (disposed) return;
        if (generation !== version.current) { schedule(100); return; }
        const transient = e instanceof ApiError && (!e.status || e.status >= 500);
        if (!opening && transient && ++failures <= 5) {
          setNotice("正在重新连接登录窗口…");
        } else {
          setError((e as Error).message);
          return;
        }
      } finally {
        polling = false;
      }
      schedule(again ? 0 : active.current ? 70 : delay);
    }
    refresh.current = () => { if (polling) again = true; else schedule(0); };
    const resume = () => { if (!document.hidden) refresh.current(); };
    document.addEventListener("visibilitychange", resume);
    void poll();
    return () => {
      disposed = true;
      document.removeEventListener("visibilitychange", resume);
      window.clearTimeout(timer);
      refresh.current = () => {};
      if (id.current === key) {
        id.current = "";
        void command("cancel", key).catch(() => {});
      }
    };
  }, [command, retry, bili]);

  useEffect(() => {
    keyboardVersion.current++;
    if (keyboard) pad.current?.focus({ preventScroll: true });
  }, [keyboard, frame?.host, frame?.popup]);

  function pressKey(key: string) {
    const owner = id.current;
    if (!owner || !keyboard || pending.current || !/^(?:[0-9]|Backspace)$/.test(key)) return;
    const current = keyboardVersion.current;
    keyQueue.current = keyQueue.current.then(async () => {
      if (current !== keyboardVersion.current || owner !== id.current) return;
      try {
        await api(endpoint, { action: "key", key, window: owner }, 6500);
        if (current === keyboardVersion.current) setNotice("");
      } catch (e) {
        if (current === keyboardVersion.current) {
          keyboardVersion.current++;
          setNotice((e as Error).message);
        }
      }
      refresh.current();
    });
  }
  async function pointer(event: PointerInput) {
    const key = id.current;
    if (!key) return;
    if (event.action === "down") await keyQueue.current;
    if (key !== id.current) return;
    await api(endpoint, { window: key, ...event }, 10000);
    if (event.action === "up" && keyboard) pad.current?.focus({ preventScroll: true });
  }
  function activity(dragging: boolean) {
    active.current = dragging;
    if (dragging) setNotice("");
    refresh.current();
  }
  async function interact(action: "check" | "save" | "reload" | "back" | "expand" | "compact") {
    if (!id.current || pending.current || active.current) return;
    if (action === "save" && !confirm(site.name + "已确认登录。" +
      (localTest ? "更新本机测试账号？不会同步到群晖。" : "保存后将切换该平台的下载账号，所有设备共用。"))) return;
    const key = id.current;
    keyboardVersion.current++;
    version.current++;
    pending.current = true;
    setNotice("");
    setBusy(action);
    try {
      const result = await command(action, key);
      if (id.current !== key) return;
      if (action === "save") {
        if (!result.ok) throw new Error("平台还没有确认，请保留窗口并重新检查。");
        id.current = ""; close(true);
      }
      else { setFrame(result); setPan(false); setKeyboard(false); }
    } catch (e) {
      if (id.current === key) {
        if (e instanceof ApiError && e.status === 410) setError(e.message);
        else setNotice((e as Error).message);
      }
    } finally {
      pending.current = false;
      setBusy("");
      if (id.current === key) refresh.current();
    }
  }
  function resize(next: number) {
    const area = viewport.current;
    const ratio = next / zoom;
    if (!area) return;
    const left = (area.scrollLeft + area.clientWidth / 2) * ratio - area.clientWidth / 2;
    const top = (area.scrollTop + area.clientHeight / 2) * ratio - area.clientHeight / 2;
    setZoom(next);
    requestAnimationFrame(() => area.scrollTo(left, top));
  }
  const hints: Partial<Record<Phase,string>> = {
    challenge: "请直接在官网完成滑块或图形验证，完成后会继续本次登录。",
    sms: "请在官网完成短信验证。点中手机号或验证码输入框后可使用数字键盘。",
    verification: "请在当前验证页完成操作。验证页关闭后会回到登录主页。",
    scanned: "已扫码，请在手机上确认",
    interrupted: "官网已退回扫码页，验证尚未完成",
    expired: "二维码已过期",
    waiting: "等待扫码",
  };
  return <dialog className={"platform-window" + (showPage ? "" : " compact-login")} ref={dialog} aria-labelledby="platform-window-name"
    onCancel={e => { e.preventDefault(); if (busy !== "save") close(false); }}>
    <div className="heading">
      <h2 id="platform-window-name"><PlatformIcon id={platform} />{site.name}扫码登录</h2>
      <button className="muted" aria-label="取消扫码" disabled={busy==="save"} onClick={() => close(false)}><X /></button>
    </div>
    {showPage && <p role="status">{(frame?.phase && hints[frame.phase]) || (platform === "douyin" ? "在官网选扫码或短信登录。点中手机号或验证码输入框后可使用数字键盘。" :
      "用" + site.name + " App 扫码并确认。若未显示二维码，请在下方官网页面点「登录」或切换至扫码。")}</p>}
    {showPage && <div className="window-bar">
      <span><ExternalLink />{frame?.host || new URL(site.url).hostname}</span>
      <div>
        <button aria-label="缩小官网页面" disabled={!frame?.frame || zoom <= 1} onClick={() => resize(zoom-1)}><ZoomOut /></button>
        <button aria-label="放大官网页面" disabled={!frame?.frame || zoom >= 4} onClick={() => resize(zoom+1)}><ZoomIn /></button>
        <button aria-label="刷新官网页面" disabled={!frame || !!busy || !!error} onClick={() => void interact("reload")}><RotateCw className={busy==="reload"?"spin":""} /></button>
      </div>
    </div>}
    {frame?.restricted && <p className="login-limit" role="alert">小红书返回安全限制（300012）。请按官网提示检查网络或反馈，原有账号会保留。</p>}
    {frame?.popup && <div className="login-popup"><strong>官网验证窗口</strong>
      <button type="button" disabled={!!busy} onClick={() => void interact("back")}><ArrowLeft />返回登录主页</button>
    </div>}
    {!error && frame?.frame && <div className="page-modes">
      <div role="group" aria-label="网页操作方式">
        <button aria-pressed={!pan} onClick={() => setPan(false)}><MousePointer2 />操作网页</button>
        <button aria-pressed={pan} onClick={() => { setPan(true); setKeyboard(false); }}><Hand />移动画面</button>
        {platform === "douyin" && <button aria-expanded={keyboard} aria-pressed={keyboard} onClick={() => {
          setKeyboard(value => !value); setPan(false); setNotice("");
        }}><Keyboard />数字键盘</button>}
      </div>
      <span>{pan ? "拖动画面调整位置，完成后切回「操作网页」。" : keyboard ? "点击官网输入框，可用电脑数字键或下方按键。" : "直接点击网页，按住滑块拖动即可验证。"}</span>
    </div>}
    <div className={"official-viewport" + (verified ? " verified" : "")} ref={viewport}>
      {error ? <div className="window-wait" role="alert">
        <p>{error}</p><button className="secondary" onClick={async () => {
          if (id.current) await command("cancel", id.current).catch(() => {});
          setRetry(x => x + 1);
        }}>重新打开</button>
      </div> : !frame ? <div className="window-wait"><LoaderCircle className="spin" />正在打开{site.name}官网…</div> :
      verified ? <div className="window-wait" role="status">
        <CircleCheck /><strong>{site.name}已确认登录</strong>
        <span>{localTest ? "点击下方按钮，保存到本机测试目录。" : "点击下方按钮保存，所有设备即可共用。"}</span>
      </div> : !frame.frame && (frame.qr || expired || step === "scanned") ? <div className="window-wait scan-card" role="status">
        {frame.qr && step === "waiting" && <img className="qr-image" src={"data:image/png;base64," + frame.qr} alt={site.name + "登录二维码"} draggable={false} />}
        {step === "scanned" && <CircleCheck />}
        <strong>{hints[step as Phase]}</strong>
        {step === "waiting" && <span>请打开{site.name} App 扫一扫，在手机上确认</span>}
        {expired && <button className="secondary" disabled={!!busy} onClick={() => void interact("reload")}><RotateCw />重新获取二维码</button>}
        {step === "interrupted" && <span>原账号没有改变。可打开官网继续验证，或用桌面客户端登录后同步。</span>}
      </div> : frame.frame ? <LoginPage name={site.name} frame={frame.frame} zoom={zoom} pan={pan} disabled={!!busy}
        send={pointer} activity={activity} warn={setNotice} /> :
      <div className="window-wait" role="status">
        <LoaderCircle className="spin" />
        <strong>{step === "loading" ? "正在获取官网二维码" : "正在确认" + site.name + "登录状态"}</strong>
        <span>本次会话已保留，请稍候。</span>
      </div>}
    </div>
    {keyboard && !error && frame?.frame && <div ref={pad} role="group" aria-label="官网数字键盘" tabIndex={0}
      className="number-pad" onKeyDown={event => {
        if (!event.ctrlKey && !event.metaKey && !event.altKey && /^(?:[0-9]|Backspace)$/.test(event.key)) {
          event.preventDefault();
          if (!event.repeat) pressKey(event.key);
        }
      }}>
      {"1234567890".split("").map(d => <button type="button" key={d} onClick={() => pressKey(d)}>{d}</button>)}
      <button type="button" aria-label="退格" onClick={() => pressKey("Backspace")}><Delete /></button>
    </div>}
    {compact && frame && !error && !verified && !frame.popup && !frame.restricted && (!showPage || frame.expanded) &&
      <button className="link" disabled={!!busy} onClick={() => void interact(frame.expanded ? "compact" : "expand")}>
        {frame.expanded ? "返回扫码模式" : (platform === "douyin" ? "打开官网操作或短信登录" : "打开官网操作")}
      </button>}
    <p className="window-help">{frame && !error && !expired ? "窗口剩余 " + Math.ceil(frame.remaining/60) + " 分钟。" : "请勿分享登录画面。"}关闭窗口不保存本次登录。</p>
    {notice && <p role="alert">{notice}</p>}
    <div className="buttons">
      <button className="secondary" disabled={busy==="save"} onClick={() => close(false)}>取消</button>
      <button className="primary" disabled={!frame || !!busy || !!error || frame.restricted || frame.popup || step === "expired"} onClick={() => void interact(verified ? "save" : "check")}>
        {busy ? <LoaderCircle className="spin" /> : verified ? <Check /> : <RotateCw />}
        {verified ? "保存登录" : "检查登录状态"}
      </button>
    </div>
  </dialog>;
}
