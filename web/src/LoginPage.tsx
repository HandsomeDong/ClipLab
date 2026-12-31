import { useEffect, useRef, type PointerEvent } from "react";

export type PointerInput = { action: "down" | "move" | "up" | "release"; x?: number; y?: number };
type Props = {
  name: string;
  frame: string;
  zoom: number;
  pan: boolean;
  disabled: boolean;
  send: (event: PointerInput) => Promise<void>;
  activity: (active: boolean) => void;
  warn: (message: string) => void;
};

type Point = PointerEvent<HTMLImageElement>;
function position(e: Point) {
  const bounds = e.currentTarget.getBoundingClientRect();
  const clamp = (n: number) => Math.max(0, Math.min(0.99999, n));
  return { x: clamp((e.clientX - bounds.left) / bounds.width), y: clamp((e.clientY - bounds.top) / bounds.height) };
}

// Forward the user's actual contact with the page. One request at a time keeps
// down/up ordered and only the most recent unsent position matters during a drag.
export default function LoginPage({ name, frame, zoom, pan, disabled, send, activity, warn }: Props) {
  const contact = useRef<{id:number; pan:boolean; x:number; y:number}>();
  const queued = useRef<PointerInput[]>([]);
  const running = useRef(false);
  const mounted = useRef(true);

  async function drain() {
    if (running.current) return;
    running.current = true;
    try {
      while (queued.current.length && mounted.current) {
        await send(queued.current.shift()!);
      }
    } catch (e) {
      queued.current = [];
      contact.current = undefined;
      await send({action:"release"}).catch(() => {});
      if (mounted.current) warn((e as Error).message);
    } finally {
      running.current = false;
      if (mounted.current && !contact.current) activity(false);
      if (mounted.current && queued.current.length) void drain();
    }
  }
  function forward(event: PointerInput) {
    const list = queued.current;
    if (event.action === "move" && list[list.length - 1]?.action === "move") list.pop();
    list.push(event);
    void drain();
  }
  function cancel() {
    const active = contact.current;
    contact.current = undefined;
    if (active && !active.pan) forward({action:"release"});
  }
  useEffect(() => {
    mounted.current = true;
    const hide = () => { if (document.hidden) cancel(); };
    window.addEventListener("blur", cancel);
    document.addEventListener("visibilitychange", hide);
    return () => {
      mounted.current = false;
      window.removeEventListener("blur", cancel);
      document.removeEventListener("visibilitychange", hide);
      if (contact.current && !contact.current.pan) activity(false);
    };
  }, []);

  function down(e: Point) {
    if (disabled || !e.isPrimary || e.button !== 0 || contact.current) return;
    e.preventDefault();
    e.currentTarget.setPointerCapture(e.pointerId);
    contact.current = { id: e.pointerId, pan, x: e.clientX, y: e.clientY };
    if (!pan) {
      activity(true);
      forward({action: "down", ...position(e)});
    }
  }
  function move(e: Point) {
    const active = contact.current;
    if (!active || active.id !== e.pointerId) return;
    if (active.pan) {
      e.currentTarget.parentElement?.scrollBy(active.x - e.clientX, active.y - e.clientY);
      active.x = e.clientX; active.y = e.clientY;
    } else {
      forward({action: "move", ...position(e)});
    }
  }
  function up(e: Point) {
    const active = contact.current;
    if (!active || active.id !== e.pointerId) return;
    contact.current = undefined;
    if (!active.pan) forward({action:"up", ...position(e)});
  }
  function lost(e: Point) {
    if (contact.current?.id === e.pointerId) cancel();
  }
  return <img alt={name + "官网实时页面"} draggable={false} className={pan ? "pan" : ""}
    width={1216} height={760} style={{width: (zoom * 100) + "%"}}
    src={"data:image/jpeg;base64," + frame}
    onContextMenu={e => e.preventDefault()}
    onPointerDown={down} onPointerMove={move} onPointerUp={up}
    onPointerCancel={lost} onLostPointerCapture={lost} />;
}
