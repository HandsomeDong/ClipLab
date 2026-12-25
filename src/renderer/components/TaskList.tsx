import { useState } from "react";
import { ChevronRight, Download, Eraser, FolderOpen, TriangleAlert } from "lucide-react";
import emptyArtwork from "./empty-tasks.svg";
import type { TaskRecord } from "../../shared/types";

interface TaskListProps {
  tasks: TaskRecord[];
  onOpenFolder: (outputPath: string) => void;
}

const statusLabels = {
  queued: "排队中",
  running: "处理中",
  succeeded: "已完成",
  failed: "失败",
  canceled: "已取消",
  interrupted: "已中断"
};

export function isActive(task: TaskRecord) {
  return task.status === "running" || task.status === "queued";
}

function taskTitle(task: TaskRecord) {
  const path = task.outputPath || (task.type === "remove_watermark" ? task.input : "");
  return path.split(/[\\/]/).pop() || task.input;
}

function TaskIcon({ task }: { task: TaskRecord }) {
  return task.type === "download" ? (
    <span className="icon-tile"><Download size={18} /></span>
  ) : (
    <span className="icon-tile mint"><Eraser size={18} /></span>
  );
}

function TaskStatus({ task }: { task: TaskRecord }) {
  return (
    <span className={`task-status ${task.status}`}>
      {statusLabels[task.status]}{task.status === "running" && ` ${task.progress}%`}
    </span>
  );
}

function NoTasks() {
  return (
    <div className="empty-state">
      <img src={emptyArtwork} alt="" />
      <strong>还没有任务</strong>
      <p>提交后可在这里查看进度</p>
    </div>
  );
}

export function RecentTasks({ tasks, onViewAll, onOpenFolder }: TaskListProps & { onViewAll: () => void }) {
  return (
    <section className="panel recent-panel" aria-label="最近任务">
      <div className="section-header">
        <h3>最近任务</h3>
        <button className="text-button" onClick={onViewAll} type="button">查看全部<ChevronRight size={15} /></button>
      </div>
      {tasks.length ? (
        <div className="recent-list">
          {tasks.slice(0, 4).map(task => {
            const output = task.status === "succeeded" && task.outputPath;
            const title = taskTitle(task);
            return (
              <button className="recent-item" key={task.id} type="button"
                onClick={() => output ? onOpenFolder(output) : onViewAll()}
                title={output ? `打开文件夹 · ${output}` : title}>
                <TaskIcon task={task} />
                <span className="truncate">{title}</span>
                <TaskStatus task={task} />
                {output && <span className="recent-folder"><FolderOpen size={16} />打开文件夹</span>}
              </button>
            );
          })}
        </div>
      ) : <NoTasks />}
    </section>
  );
}

const filters = {
  全部: () => true,
  进行中: isActive,
  已完成: (task: TaskRecord) => task.status === "succeeded",
  未完成: (task: TaskRecord) => !isActive(task) && task.status !== "succeeded"
};

export function TaskList({ tasks, onOpenFolder }: TaskListProps) {
  const [filter, setFilter] = useState<keyof typeof filters>("全部");
  const filtered = tasks.filter(filters[filter]);

  return (
    <>
      <div className="task-filters" role="group" aria-label="按状态筛选任务">
        {(Object.keys(filters) as (keyof typeof filters)[]).map(name => (
          <button type="button" key={name} aria-pressed={filter === name} onClick={() => setFilter(name)}>
            {name} <span>{tasks.filter(filters[name]).length}</span>
          </button>
        ))}
      </div>
      {!tasks.length ? <NoTasks /> : !filtered.length ? (
        <div className="empty-state">暂无{filter}的任务</div>
      ) : (
        <div className="task-list" key={filter}>
          {filtered.map(task => {
            const warnings = Array.isArray(task.metadata.warnings) ? task.metadata.warnings.filter(Boolean) : [];
            const { outputPath } = task;
            return (
              <article key={task.id} className="task-card">
                <header className="task-header">
                  <TaskIcon task={task} />
                  <div>
                    <h4>{task.type === "download" ? "链接下载" : "去水印"}</h4>
                    <time dateTime={task.updatedAt}>{new Date(task.updatedAt).toLocaleString()}</time>
                  </div>
                  <TaskStatus task={task} />
                </header>
                <p className="task-input">{task.input}</p>
                {isActive(task) && <progress aria-label="任务进度" value={task.progress} max="100" />}
                {task.errorMessage && <p className="error-text">{task.errorMessage}</p>}
                {warnings.map((warning, i) => (
                  <p key={i} className="warning"><TriangleAlert size={16} />{warning}</p>
                ))}
                {outputPath && (
                  <div className="task-output">
                    <span>{outputPath}</span>
                    {task.status === "succeeded" && (
                      <button type="button" className="text-button" onClick={() => onOpenFolder(outputPath)}>
                        <FolderOpen size={16} />打开文件夹
                      </button>
                    )}
                  </div>
                )}
              </article>
            );
          })}
        </div>
      )}
    </>
  );
}
