import type { LoginPlatform } from "../../shared/platforms";

const colors = { douyin: "#171922", kuaishou: "#ff590e", xiaohongshu: "#ff2549", bilibili: "#12a9dc", tiktok: "#10121a" };
const note = "M10 4h2.4c.2 2.1 1.4 3.3 3.6 3.4v2.5c-1.3-.1-2.5-.5-3.6-1.3v4.1a4.1 4.1 0 1 1-4.1-4.1v2.5a1.6 1.6 0 1 0 1.7 1.6Z";

export function PlatformIcon({ id }: { id: LoginPlatform }) {
  return (
    <svg viewBox="0 0 20 20" className="platform-icon" aria-hidden="true" fill="white">
      <rect width="20" height="20" rx="5" fill={colors[id]} />
      {(id === "douyin" || id === "tiktok") && <>
        <path d={note} fill="#ff3967" />
        <path d={note} transform="translate(-1 -1)" fill="#29e7ea" />
        <path d={note} transform="translate(-.5 -.5)" />
      </>}
      {id === "kuaishou" && <>
        <path d="M5 7.6h7a1.6 1.6 0 0 1 1.6 1.6v5A1.6 1.6 0 0 1 12 16H5a1.6 1.6 0 0 1-1.6-1.6V9.2A1.6 1.6 0 0 1 5 7.6Zm9.4 2 2.7-1.5v7.3l-2.7-1.5Z"/>
        <circle cx="6.3" cy="5" r="1.85" /><circle cx="11.5" cy="4.7" r="2.2" />
        <circle cx="8.6" cy="11.8" r="2.1" stroke="#ff590e" strokeWidth="1.2" />
      </>}
      {id === "xiaohongshu" && <text x="10" y="12.4" textAnchor="middle" fontWeight="bold" fontSize="6">小红书</text>}
      {id === "bilibili" && <g fill="none" stroke="white" strokeWidth="1.5" strokeLinecap="round">
        <rect x="3.6" y="6" width="12.8" height="10" rx="2.5" />
        <path d="M6 3.5 8.5 6m5.5-2.5L11.5 6M7.5 10v2m5-2v2" />
      </g>}
    </svg>
  );
}
