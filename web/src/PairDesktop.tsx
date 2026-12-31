import { useEffect, useRef, useState } from "react";
import { Check, Copy, LoaderCircle, MonitorSmartphone, X } from "lucide-react";
import { sites, type LoginPlatform } from "../../src/shared/platforms";
import { api, localTest } from "./api";
import { newWindow } from "./OfficialWindow";

type Status = { state: "waiting" | "checking" | "saved" | "expired" | "failed"; remaining: number; code?: string; file?: string };

export default function PairDesktop({ platform, close }: { platform: LoginPlatform; close: (saved: boolean) => void }) {
  const name = sites[platform].name;
  const modal = useRef<HTMLDialogElement>(null);
  const [result, setResult] = useState<Status>();
  const [retry, setRetry] = useState(0);
  const [error, setError] = useState("");
  const [copied, setCopied] = useState("");
  useEffect(() => {
    const el = modal.current!;
    el.showModal();
    return () => el.close();
  }, []);
  useEffect(() => {
    const key = newWindow();
    let disposed = false, timer = 0;
    const send = (action: string) => api<Status>("settings/pair/" + platform, { action, window: key });
    setResult(undefined); setError(""); setCopied("");
    async function refresh(open: boolean) {
      try {
        const data = await send(open ? "start" : "view");
        if (disposed) {
          if (open) void send("cancel").catch(() => {});
          return;
        }
        setResult(old => data.state === "waiting" ? { ...old, ...data } : data);
        setError("");
        if (data.state === "checking" || data.state === "waiting") timer = window.setTimeout(() => refresh(false), 1700);
      } catch (err) {
        if (!disposed) {
          setError((err as Error).message);
          if (!open) timer = window.setTimeout(() => refresh(false), 3000);
        }
      }
    }
    void refresh(true);
    return () => {
      disposed = true;
      window.clearTimeout(timer);
      void send("cancel").catch(() => {});
    };
  }, [platform, retry]);
  const saved = result?.state === "saved";
  const failed = result?.state === "failed" || result?.state === "expired";
  const exit = () => close(saved);
  return <dialog ref={modal} className="platform-window compact-login pairing" aria-labelledby="pair-title"
      onCancel={e => { e.preventDefault(); exit(); }}>
    <div className="heading">
      <h2 id="pair-title"><MonitorSmartphone />同步{name}登录</h2>
      <button className="muted" aria-label="关闭配对" onClick={exit}><X /></button>
    </div>
    {error && <p role="alert">{error}</p>}
    {result?.state === "waiting" ? <>
      <p>在 Windows 版 ClipLab 的「设置 → 平台登录」中登录{name}，再点「同步到网页」。</p>
      <label>接收地址<input readOnly value={location.origin} onFocus={e => e.target.select()} /></label>
      {result.code ? <label>一次性配对码
        <div className="secret"><input readOnly value={result.code} aria-label="一次性配对码" onFocus={e => e.target.select()} />
          <button className="link" onClick={async () => {
            try { await navigator.clipboard.writeText(result.code!); setCopied("已复制"); }
            catch { setCopied("请手动复制"); }
          }}><Copy />{copied || "复制"}</button>
        </div>
      </label> : <><p>用群晖 File Station 在项目的 <b>data</b> 目录打开以下文件，将里面的配对码粘贴到客户端。</p>
        <code>{result.file}</code></>}
      <p className="window-help">仅本次有效，剩余 {Math.ceil(result.remaining / 60)} 分钟。请勿分享配对码，关闭窗口将取消配对。</p>
      <p>{localTest ? "仅更新本机测试账号，群晖不变。" : "通过验证后，此平台将切换为同步的账号，所有设备共用。"}</p>
    </> : <div className="window-wait" role="status">
      {saved ? <><Check /><strong>{name}账号已验证并保存</strong></> :
        failed ? <><strong>{result.state === "expired" ? "配对已过期" : "未能验证账号，原有账号未更改"}</strong>
          <span>请在桌面端确认登录状态，检查官网是否要求补充验证。</span></> :
        !error && <><LoaderCircle className="spin" />{result ? "正在向平台确认登录状态" : "正在准备配对"}</>}
    </div>}
    <div className="buttons">
      <button className={saved ? "primary" : "secondary"} onClick={exit}>{saved ? "完成" : "关闭"}</button>
      {(failed || (!result && error)) && <button className="primary" onClick={() => setRetry(t => t + 1)}>重新配对</button>}
    </div>
  </dialog>;
}
