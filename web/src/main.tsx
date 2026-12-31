import React, { useCallback, useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import {
  ArrowDownToLine, ArrowRight, BadgeCheck, Check, ChevronRight, CircleAlert, ClipboardPaste,
  CloudDownload, Inbox, KeyRound, ListChecks, LoaderCircle, Plus, RotateCw, Settings2, Trash2, X
} from "lucide-react";
import { platforms, sites, firstShareLink, type LoginPlatform } from "../../src/shared/platforms";
import { PlatformIcon } from "../../src/renderer/components/PlatformIcon";
import { api, bytes, localTest, type Feed, type Job, type JobStatus, type Session, type SubmitResult } from "./api";
import Settings from "./Settings";
import "./style.css";

const labels = { queued: "排队中", running: "下载中", succeeded: "已完成", failed: "失败", canceled: "已取消" };
const pages = [
  { id: "home", label: "下载", icon: CloudDownload },
  { id: "tasks", label: "任务", icon: ListChecks },
  { id: "settings", label: "设置", icon: Settings2 }
] as const;
type Page = (typeof pages)[number]["id"];
type Filter = JobStatus | "today" | "";

function initialDraft() {
  if (!location.hash.startsWith("#share=")) return "";
  const value = location.hash.slice(7);
  history.replaceState(null, "", "/");
  try { return decodeURIComponent(value).slice(0, 8192); } catch { return ""; }
}

function Brand() {
  return <span className="brand"><img src="/icon-192.png" alt="" />ClipLab</span>;
}

function Login({ setup, done }: { setup: boolean; done: () => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  return <main className="gate"><form className="card login" onSubmit={async e => {
    e.preventDefault();
    const data = new FormData(e.currentTarget);
    if (setup && data.get("repeat") !== data.get("password")) return setError("两次输入的密码不一致。");
    setBusy(true);
    try {
      await api("login", { password: data.get("password"), setupCode: data.get("setupCode") });
      done();
    } catch (err) { setError((err as Error).message); }
    finally { setBusy(false); }
  }}>
    <Brand />
    <h1>{setup ? "设置访问密码" : "登录下载中心"}</h1>
    <p>{setup ? "首次使用，请在群晖项目的 data 文件夹中打开 setup-code.txt，输入其中的一次性初始化码。" : "登录后可以向 NAS 提交链接，查看两部手机的下载任务。"}</p>
    {setup && <label>初始化码<input required autoComplete="one-time-code" name="setupCode" placeholder="输入文件中的初始化码" /></label>}
    <label>访问密码<input required type="password" name="password" autoComplete={setup ? "new-password" : "current-password"} minLength={setup ? 10 : 1} maxLength={256} placeholder={setup ? "至少 10 位字符" : "输入访问密码"} /></label>
    {setup && <label>确认密码<input required type="password" name="repeat" autoComplete="new-password" placeholder="再输入一次访问密码" /></label>}
    {error && <p className="error" role="alert">{error}</p>}
    <button className="primary" disabled={busy}>{busy ? <LoaderCircle className="spin" /> : <KeyRound />}{setup ? "设置并登录" : "登录"}</button>
  </form></main>;
}

type Notify = (text: string, bad?: boolean) => void;

function Composer({ draft, onDraft, notify, refresh }: {
  draft: string[]; onDraft: (next: string[]) => void; notify: Notify; refresh: () => void;
}) {
  const [sending, setSending] = useState(false);
  const refs = useRef<(HTMLTextAreaElement | null)[]>([]);
  const update = (index: number, text: string) => onDraft(draft.map((d, i) => index === i ? text : d));
  async function paste(index: number) {
    try {
      const value = await navigator.clipboard.readText();
      if (!value) throw Error();
      update(index, value.slice(0, 8192));
    } catch {
      refs.current[index]?.focus();
      notify("请在输入框内长按粘贴，或使用 Ctrl / ⌘ + V。");
    }
  }
  async function send(e: React.FormEvent) {
    e.preventDefault();
    const shareUrls = draft.map(v => v.trim()).filter(Boolean);
    if (sending || !shareUrls.length) return;
    setSending(true);
    try {
      const response = await api<SubmitResult>("tasks/download", { shareUrls });
      onDraft(response.failed.length ? response.failed.map(r => shareUrls[r.index]) : [""]);
      notify(response.message, !!response.failed.length);
      refresh();
    } catch (err) { notify((err as Error).message, true); }
    finally { setSending(false); }
  }
  return <form className="card composer" onSubmit={send}>
    <h1>下载视频与图文</h1>
    <div className="sites">{platforms.map(id => <span key={id}><PlatformIcon id={id} />{id === "bilibili" ? "B 站" : sites[id].name}</span>)}</div>
    {draft.map((text, index) => {
      const match = firstShareLink(text);
      return <div className="inputbox" key={index}>
        <textarea ref={node => { refs.current[index] = node; }} value={text} rows={index === 0 ? 4 : 2}
          disabled={sending} spellCheck={false} aria-label={"分享文案 " + (index + 1)} maxLength={8192}
          placeholder="粘贴分享文案或链接，每框一条" onChange={e => update(index, e.target.value)}
          onKeyDown={e => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) void send(e); }} />
        <div className="textboxbar">
          <small>{match ? "已识别 · " + sites[match.platform].name : text ? "未识别到作品链接" : ""}</small>
          {text || draft.length > 1
            ? <button disabled={sending} type="button" onClick={() => onDraft(draft.length > 1 ? draft.filter((_, i) => index !== i) : [""])}><X />{draft.length > 1 ? "移除" : "清空"}</button>
            : <button type="button" disabled={sending} onClick={() => paste(index)}><ClipboardPaste />粘贴</button>}
        </div>
      </div>;
    })}
    <div className="actions">
      <button type="button" className="secondary" disabled={sending || draft.length >= 20} onClick={() => {
        onDraft([...draft, ""]);
        requestAnimationFrame(() => refs.current[draft.length]?.focus());
      }}><Plus />添加链接</button>
      <button className="primary" disabled={sending || !draft.some(s => s.trim())}>
        {sending ? <LoaderCircle className="spin" /> : <ArrowDownToLine />}{sending ? "正在提交" : "提交下载"}</button>
    </div>
  </form>;
}

function JobRow({ task, perform }: { task: Job; perform: (path: string, success: string) => void }) {
  const [open, setOpen] = useState(false);
  const pending = task.status === "running";
  const title = task.title || task.link;
  const timestamp = new Date(task.created * 1000).toLocaleString("zh-CN", {month:"numeric",day:"numeric",hour:"2-digit",minute:"2-digit"});
  const cancel = task.status === "queued";
  return <article className="job">
    <button className="jobhead" aria-expanded={open} onClick={() => setOpen(!open)}>
      <PlatformIcon id={task.platform} />
      <span className="jobtitle"><strong>{title}</strong><small>{sites[task.platform].name} · {timestamp}{task.bytes > 0 ? " · " + bytes(task.bytes) : ""}</small></span>
      <span className={"badge " + task.status}>{pending ? task.progress + "%" : labels[task.status]}</span>
      <ChevronRight className={open ? "open" : ""}/>
    </button>
    {pending && <progress aria-label="下载进度" value={task.progress} max="100" />}
    {task.message && <p className={task.status === "failed" ? "error" : "hint"}>{task.message}</p>}
    {open && <div className="detail">
      {task.title && <b>{task.title}</b>}
      <div>{task.link}</div>
      <div>保存位置　{task.path || task.folder || "素材根目录"}</div>
      {!pending && <button className="link" onClick={() => {
        if (task.status === "succeeded" && !confirm("再下载一份？现有文件会保留，部分链接可能需要重新粘贴。")) return;
        perform("tasks/" + task.id + (cancel ? "/cancel" : "/retry"), cancel ? "已取消任务" : "已重新排队");
      }}>{cancel ? <X /> : <RotateCw />}{cancel ? "取消任务" : "重新下载"}</button>}
    </div>}
  </article>;
}

function Dashboard({ draft, onDraft, signOut }: { draft:string[]; onDraft:(v:string[]) => void; signOut?: () => void }) {
  const [page, setPage] = useState<Page>(location.hash === "#settings" ? "settings" : "home");
  const [filter, setFilter] = useState<Filter>("");
  const [platform, setPlatform] = useState<LoginPlatform | "">("");
  const [offset, setOffset] = useState(0);
  const [feed, setFeed] = useState<Feed>({tasks: [], counts: {}, paused: ""});
  const [online, setOnline] = useState(true);
  const [toast, setToast] = useState<{ text: string; bad: boolean }>();
  const version = useRef(0);
  const notify = useCallback<Notify>((text, bad=false) => setToast({text, bad}), []);
  const home = page === "home";
  const query = page === "tasks" ? "status=" + filter + "&platform=" + platform + "&offset=" + offset + "&limit=21" : "limit=5";
  const refresh = useCallback(async () => {
    const current = ++version.current;
    try {
      const result = await api<Feed>("tasks?" + query);
      if (current === version.current) { setFeed(result); setOnline(true); }
    } catch { if (current === version.current) setOnline(false); }
  }, [query]);
  useEffect(() => {
    const es = new EventSource("/api/events");
    es.onmessage = () => void refresh();
    es.onerror = () => void refresh();
    const resume = () => { if (!document.hidden) void refresh(); };
    const timer = window.setInterval(resume, 15000);
    document.addEventListener("visibilitychange", resume);
    void refresh();
    return () => { es.close(); window.clearInterval(timer); document.removeEventListener("visibilitychange", resume); };
  }, [refresh]);
  useEffect(() => {
    if (!toast) return;
    const timer = setTimeout(() => setToast(undefined), 4300);
    return () => clearTimeout(timer);
  }, [toast]);
  const go = (page: Page, state: Filter = "") => {
    if (location.hash === "#settings" && page !== "settings") history.replaceState(null, "", location.pathname);
    setPage(page); setFilter(state); setPlatform(""); setOffset(0); window.scrollTo(0, 0);
  };
  async function perform(path: string, success: string) {
    try { await api(path, {}); notify(success); setOffset(0); void refresh(); }
    catch (err) { notify((err as Error).message, true); }
  }
  const counts = feed.counts;
  const tasks = <section className="card tasklist">
    <div className="heading">
      {home ? <><h2>最近任务</h2><button className="link" onClick={() => go("tasks")}>全部任务 <ArrowRight /></button></> :
        <><h1>下载任务</h1><button className="muted" onClick={() => {
          if (confirm("清除所有已结束任务的记录？已下载的素材会保留。")) void perform("history/clear", "已清除历史记录，素材已保留");
        }}><Trash2 />清除记录</button></>}
    </div>
    {!home && <div className="filters">
      <select aria-label="任务状态" value={filter} onChange={e => { setFilter(e.target.value as Filter); setOffset(0); }}>
        <option value="">全部状态</option>
        <option value="today">今日完成</option>
        {Object.entries(labels).map(([id, name]) => <option value={id} key={id}>{name}</option>)}
      </select>
      <select aria-label="筛选平台" value={platform} onChange={e => { setPlatform(e.target.value as LoginPlatform | ""); setOffset(0); }}>
        <option value="">全部平台</option>
        {platforms.map(id => <option value={id} key={id}>{sites[id].name}</option>)}
      </select>
    </div>}
    {!feed.tasks.length ? <div className="empty"><Inbox /><strong>{online ? "暂无任务" : "暂时无法获取任务"}</strong>
      <small>{home ? "提交后就可以关闭页面，NAS 会继续下载" : "这里会显示符合条件的下载任务"}</small></div>
      : feed.tasks.slice(0, home ? 5 : 20).map(t => <JobRow key={t.id} task={t} perform={perform} />)}
    {!home && (offset > 0 || feed.tasks.length > 20) && <div className="pager">
      <button disabled={!offset} onClick={() => setOffset(offset - 20)}>上一页</button>第 {offset / 20 + 1} 页
      <button disabled={feed.tasks.length <= 20} onClick={() => setOffset(offset + 20)}>下一页</button></div>}
  </section>;
  return <>
    <header><div className="top"><Brand /><nav>{pages.map(({id, icon: Icon, label}) =>
      <button key={id} className={page === id ? "selected" : ""} aria-current={page === id ? "page" : undefined}
        onClick={() => go(id)}><Icon />{label}</button>)}</nav>
      <span className={online ? "connection" : "connection off"}><i />{online ? localTest ? "本机测试" : "NAS 在线" : "连接中断"}</span></div></header>
    <main>
      {(!online || feed.paused) && <div role="alert" className="warning"><CircleAlert />
        {!online ? "无法连接 NAS，请检查网络。" : feed.paused}<button onClick={refresh}>刷新</button></div>}
      {home ? <div className="overview">
        <Composer draft={draft} onDraft={onDraft} notify={notify} refresh={refresh} />
        <div className="card stats">
          <button onClick={() => go("tasks","today")}><span><BadgeCheck />今日完成</span><strong>{counts.today || 0}</strong></button>
          <button onClick={() => go("tasks","running")}><span><CloudDownload />下载中</span><strong>{counts.running || 0}</strong></button>
          <button onClick={() => go("tasks","failed")}><span><CircleAlert />失败</span><strong>{counts.failed || 0}</strong></button>
        </div>
        {tasks}
      </div> : page === "tasks" ? tasks : <Settings notify={notify} signOut={signOut} />}
    </main>
    {toast && <div role="status" className={"toast" + (toast.bad ? " bad" : "")}>{toast.bad ? <CircleAlert /> : <Check />}{toast.text}</div>}
  </>;
}

function App() {
  const [draft, setDraft] = useState(() => [initialDraft()]);
  const [session, setSession] = useState<Session>();
  const [error, setError] = useState("");
  const check = useCallback(() => {
    setError("");
    api<Session>("session").then(setSession).catch(err => setError(err.message));
  }, []);
  useEffect(() => {
    check();
    window.addEventListener("signed-out", check);
    return () => window.removeEventListener("signed-out", check);
  }, [check]);
  if (error) return <main className="gate"><button className="secondary" onClick={check}>{error} 点击重试</button></main>;
  if (!session) return <main className="gate"><LoaderCircle className="spin" /></main>;
  if (!session.authenticated) return <Login setup={session.setup} done={check} />;
  return <Dashboard draft={draft} onDraft={setDraft}
    signOut={session.passwordless ? undefined : () => { setDraft([""]); check(); }} />;
}

createRoot(document.getElementById("root")!).render(<App />);
