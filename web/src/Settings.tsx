import { useCallback, useEffect, useState } from "react";
import { Check, Copy, Folder, HardDrive, KeyRound, LogOut, MonitorSmartphone, QrCode, ShieldCheck, Smartphone } from "lucide-react";
import { platforms, sites, type LoginPlatform } from "../../src/shared/platforms";
import { validCookieHeader } from "../../src/shared/cookie-transfer";
import { PlatformIcon } from "../../src/renderer/components/PlatformIcon";
import { api, bytes, localTest, type SettingsData } from "./api";
import OfficialWindow from "./OfficialWindow";
import PairDesktop from "./PairDesktop";
import CookieImport, { saveVerifiedCookie } from "./CookieImport";

type Props = { notify: (message: string, bad?: boolean) => void; signOut?: () => void };

export default function Settings({ notify, signOut }: Props) {
  const [data, setData] = useState<SettingsData>();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [editing, setEditing] = useState<LoginPlatform>();
  const [scanning, setScanning] = useState<LoginPlatform>();
  const [pairing, setPairing] = useState<LoginPlatform>();
  const [token, setToken] = useState("");
  const load = useCallback(async () => {
    try { setData(await api<SettingsData>("settings")); setError(""); }
    catch (err) { setError((err as Error).message); }
  }, []);
  useEffect(() => {
    void load();
    const refresh = () => { if (!document.hidden) void load(); };
    document.addEventListener("visibilitychange", refresh);
    return () => document.removeEventListener("visibilitychange", refresh);
  }, [load]);
  async function run(action: () => Promise<void>) {
    if (busy) return;
    setBusy(true);
    try { await action(); }
    catch (err) { notify((err as Error).message, true); }
    finally { setBusy(false); }
  }
  if (error) return <button className="secondary" onClick={load}>{error} 点击重试</button>;
  if (!data) return <p>正在读取设置…</p>;
  const prefs = data.preferences;
  const saveCookie = (id: LoginPlatform, value: string) => run(async () => {
    await saveVerifiedCookie(id, value);
    setEditing(undefined);
    await load();
    notify(value ? "已验证并切换为手填账号" : "已移除该登录信息");
  });
  const useAccount = (id: LoginPlatform, method: string) => run(async () => {
    await api("settings/use/" + id + "/" + method, {});
    await load(); notify("已切换下载账号");
  });
  return <div className="settings">
    <form className="card" key={JSON.stringify(prefs)} onSubmit={e => {
      e.preventDefault();
      const values = new FormData(e.currentTarget);
      void run(async () => {
        await api("settings", {
          layout: values.get("layout"), reserveGB: Number(values.get("reserveGB")),
          concurrency: Number(values.get("concurrency")), retentionDays: Number(values.get("retentionDays"))
        });
        await load(); notify("已保存下载设置");
      });
    }}>
      <h2><Folder />下载设置</h2>
      <div className="storage"><HardDrive /><div><strong>素材目录 · /{data.directory}</strong>
        <p>可用 {bytes(data.free)}，总计 {bytes(data.total)}</p></div></div>
      <p>{localTest ? "本机测试使用独立目录，下载和设置均不会同步到群晖。" : "实际位置由群晖 Compose 的素材目录挂载决定。更改分类仅影响新提交的任务。"}</p>
      <label className="row">保存方式<select name="layout" defaultValue={prefs.layout}>
        <option value="flat">直接存入素材目录</option><option value="platform">按平台分类</option><option value="month">按平台和月份分类</option>
      </select></label>
      <label className="row">同时下载<select name="concurrency" defaultValue={prefs.concurrency}>{[1,2,3].map(n => <option key={n} value={n}>{n} 个任务</option>)}</select></label>
      <label className="row">预留空间（GB）<input name="reserveGB" type="number" inputMode="numeric" defaultValue={prefs.reserveGB} min={0} max={10000} required /></label>
      <label className="row">历史保留（天）<input name="retentionDays" type="number" inputMode="numeric" defaultValue={prefs.retentionDays} min={1} max={3650} required /></label>
      <button className="primary" disabled={busy}><Check />保存设置</button>
    </form>

    <section className="card">
      <h2><ShieldCheck />平台登录</h2>
      <p>{localTest ? "本机验证版，账号只保存在这台电脑，不会同步到群晖。" : "每个平台使用一个下载账号，所有设备共用。"}在 PC 端点「复制所有 Cookie」，在下方粘贴一次即可批量导入。</p>
      {!window.isSecureContext && <p>当前为 HTTP，仅在可信内网使用。建议通过 HTTPS 登录。</p>}
      <CookieImport accounts={data.accounts} busy={busy} run={run} refresh={async () => {
        setEditing(undefined);
        await load();
      }} />
      {platforms.map(id => {
        const mode = data.accounts[id];
        const desktop = ["xiaohongshu", "tiktok"].includes(id) || (!data.browser && id !== "bilibili");
        return <div key={id}>
        <div className="row login-method"><span><PlatformIcon id={id} /><span className="site-account">
          {sites[id].name}
          {mode && <small>{{ browser: "官网会话", desktop: "客户端同步", qr: "扫码登录", manual: "手填 Cookie" }[mode]} · 使用中</small>}
        </span></span>
          <div className="site-options">
            {desktop ? <button className="secondary" disabled={busy} onClick={() => setPairing(id)}>
              <MonitorSmartphone />客户端同步</button> : <button className="secondary" disabled={busy} onClick={() => setScanning(id)}>
              <QrCode />{mode === "qr" || mode === "browser" ? "重新扫码" : "扫码登录"}</button>}
            <button className="link" disabled={busy} onClick={() => setEditing(editing === id ? undefined : id)}>
              {editing === id ? "收起" : mode ? "管理" : "更多"}</button>
          </div></div>
        {editing === id && <div className="inline account-actions">
          <div className="buttons">
            {!desktop && <button className="secondary" disabled={busy} onClick={() => setPairing(id)}><MonitorSmartphone />客户端同步</button>}
            {desktop && data.browser && <button className="secondary" disabled={busy} onClick={() => setScanning(id)}><QrCode />官网扫码</button>}
            {data.browser && data.profiles[id] && data.cookies[id] && <button className="link" disabled={busy}
              onClick={() => useAccount(id, mode === "browser" ? "cookie" : "browser")}>
              {mode === "browser" ? "切换至已保存的 Cookie" : "切换至官网会话"}</button>}
          </div>
        </div>}
        {editing === id && data.browser && data.profiles[id] && <div className="inline">
          <small>{mode === "browser" ? "当前使用官网会话。移除后将使用其他已保存的登录方式或游客模式。" : "保留的官网会话未启用。"}</small>
          <button className="danger" disabled={busy} onClick={() => {
            if (confirm(localTest ? "仅移除本机测试版的" + sites[id].name + "扫码会话？" :
              "从 NAS 移除" + sites[id].name + "官网会话？已下载文件保留。")) void run(async () => {
              await api("settings/login/" + id, { action: "remove" });
              await load(); notify("已移除扫码会话");
            });
          }}>移除扫码会话</button>
        </div>}
        {editing === id && <form className="inline" onSubmit={e => {
          e.preventDefault(); const text = String(new FormData(e.currentTarget).get("cookie") || "").trim();
          if (!validCookieHeader(text)) return notify("请粘贴单个平台的 Cookie。复制了全部内容请用上方批量导入。", true);
          if (text && (!data.cookies[id] || confirm("验证成功后将替换该平台原有的 Cookie，确认继续？"))) void saveCookie(id, text);
        }}>
          <input type="password" aria-label={sites[id].name + " Cookie"} autoComplete="off" required maxLength={32768} name="cookie" placeholder="name=value; name2=value2" />
          <div className="buttons"><button className="secondary" disabled={busy}>验证并使用</button>
            {data.cookies[id] && <button type="button" className="danger" disabled={busy} onClick={() => {
              if (confirm("移除 " + sites[id].name + " 的 Cookie？")) void saveCookie(id, "");
            }}>移除 Cookie</button>}</div>
        </form>}
      </div>})}
      {pairing && <PairDesktop platform={pairing} close={saved => {
        setPairing(undefined); void load();
        if (saved) { setEditing(undefined); notify(sites[pairing].name + "已从客户端同步"); }
      }} />}
      {scanning && <OfficialWindow platform={scanning} close={saved => {
        setScanning(undefined);
        if (saved) { setEditing(undefined); notify(sites[scanning].name + (localTest ? "登录已保存在本机" : "登录已保存，所有设备共用")); void load(); }
      }} />}
    </section>

    <section className="card">
      <h2><Smartphone />手机快捷提交</h2>
      {signOut && <>
        <p>令牌只允许提交下载。仅显示一次，重新生成会让旧令牌失效。</p>
        <div className="buttons">
          <button className="secondary" disabled={busy} onClick={() => {
            if (data.tokenSet && !confirm("原有的手机快捷指令将需要更新令牌，确认重新生成？")) return;
            void run(async () => { setToken((await api<{token:string}>("token/create", {})).token); await load(); });
          }}>{data.tokenSet ? "重新生成令牌" : "生成提交令牌"}</button>
          {data.tokenSet && <button className="danger" disabled={busy} onClick={() => {
            if (confirm("撤销令牌后，原快捷指令将不能提交任务。")) void run(async () => {
              await api("token/revoke", {}); setToken(""); await load(); notify("令牌已撤销");
            });
          }}>撤销令牌</button>}
        </div>
        {token && <div className="secret"><input readOnly aria-label="一次性显示的提交令牌" value={token} onFocus={e => e.target.select()} />
          <button className="link" onClick={async () => {
            try { await navigator.clipboard.writeText(token); notify("已复制令牌"); }
            catch { notify("请长按输入框复制令牌。"); }
          }}><Copy />复制</button></div>}
      </>}
      <details><summary>配置 iPhone 快捷指令</summary>
        <p>在共享表单接收文本与 URL，添加“获取 URL 内容”。使用 POST 方法，将请求体设为 JSON。</p>
        <code>{location.origin}/api/tasks/download</code>
        <p>{signOut ? "请求头 Authorization 填写 Bearer、空格和令牌。" : "添加请求头 X-ClipLab，值填 web。"}
          JSON 文本字段 shareUrl 选择快捷指令输入，读取返回值 message 作为通知。</p>
      </details>
      <details><summary>在安卓手机使用分享菜单</summary>
        <p>通过 HTTPS 用兼容的 Chrome 安装此网页应用。在系统分享面板选择 ClipLab，检查链接后提交。若没有该选项，复制链接后在下载页粘贴。</p>
      </details>
    </section>

    {signOut && <section className="card">
      <h2><KeyRound />访问安全</h2>
      <details><summary>修改访问密码</summary>
        <form className="inline" onSubmit={e => {
          e.preventDefault();
          const form = new FormData(e.currentTarget);
          if (form.get("repeat") !== form.get("next")) return notify("两次输入的密码不一致。", true);
          void run(async () => { await api("password", {password: form.get("current"), newPassword: form.get("next")}); signOut(); });
        }}>
          <input required type="password" name="current" autoComplete="current-password" aria-label="当前密码" placeholder="当前密码" />
          <input required minLength={10} type="password" name="next" autoComplete="new-password" aria-label="新密码" placeholder="新密码，至少 10 位" />
          <input required type="password" name="repeat" autoComplete="new-password" aria-label="确认新密码" placeholder="再次输入新密码" />
          <p>修改后所有设备需要重新登录，快捷指令令牌也会撤销。</p>
          <button className="secondary" disabled={busy}>确认修改</button>
        </form>
      </details>
      <button className="danger" disabled={busy} onClick={() => void run(async () => { await api("logout", {}); signOut(); })}><LogOut />退出当前设备</button>
    </section>}
  </div>;
}
