import { ScrollText } from "lucide-react";
import type { LogRecord } from "../../shared/types";

const sourceLabels = { desktop: "桌面端", api: "API", task: "任务", remote_web: "手机端" };
const levels = { info: "信息", warning: "警告", error: "错误" };

export function LogPanel({ logs }: { logs: LogRecord[] }) {
  if (!logs.length) {
    return (
      <div className="empty-state">
        <span className="empty-icon"><ScrollText size={30} /></span>
        <strong>暂无日志</strong>
        <p>任务的处理记录会显示在这里</p>
      </div>
    );
  }

  return (
    <div className="log-list">
      {logs.map(log => (
        <article key={log.id} className={`log-card ${log.level}`}>
          <header>
            <strong>{sourceLabels[log.source]}</strong>
            {log.level !== "info" && <span>{levels[log.level]}</span>}
            <time dateTime={log.createdAt}>{new Date(log.createdAt).toLocaleString()}</time>
          </header>
          <p>{log.message}</p>
          {log.taskId && <small>任务 ID　{log.taskId}</small>}
        </article>
      ))}
    </div>
  );
}
