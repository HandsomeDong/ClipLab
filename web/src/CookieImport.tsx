import { useRef, useState } from "react";
import { Check, CircleAlert, ClipboardPaste, LoaderCircle, X } from "lucide-react";
import { maxCookieBundle, parseCookies, validCookieHeader } from "../../src/shared/cookie-transfer";
import { sites, type LoginPlatform } from "../../src/shared/platforms";
import { api, ApiError, type SettingsData } from "./api";

export function saveVerifiedCookie(id: LoginPlatform, value: string) {
  return api("settings/cookies/" + id, { value, verify: true }, 40000);
}

type Props = {
  accounts: SettingsData["accounts"];
  busy: boolean;
  run: (action: () => Promise<void>) => Promise<void>;
  refresh: () => Promise<void>;
};
type Result = { id: LoginPlatform; error?: string };

export default function CookieImport({ accounts, busy, run, refresh }: Props) {
  const input = useRef<HTMLInputElement>(null);
  const [preview, setPreview] = useState<LoginPlatform[]>([]);
  const [error, setError] = useState("");
  const [current, setCurrent] = useState<LoginPlatform>();
  const [results, setResults] = useState<Result[]>([]);

  // Keep the pasted credentials out of React state, storage and notifications.
  function previewText(value: string) {
    const entries = parseCookies(value);
    setPreview(entries?.map(([id]) => id) ?? []);
    setResults([]);
    setError(!value || entries ? "" : validCookieHeader(value)
      ? "这是单个平台的 Cookie，请在下方对应平台的「更多」或「管理」里粘贴。"
      : "无法识别，请在 PC 端点「复制所有 Cookie」后完整粘贴。");
  }
  function clear() {
    if (input.current) input.current.value = "";
    previewText("");
  }
  function submit() {
    const field = input.current;
    if (busy || !field) return;
    const entries = parseCookies(field.value);
    if (!entries) return previewText(field.value);
    clear();
    void run(async () => {
      // Use the same verified, platform-specific save as the individual form.
      // Serial checks let the NAS reuse its browser without concurrent logins.
      try {
        for (const [id, value] of entries) {
          setCurrent(id);
          let failure: string | undefined;
          try {
            await saveVerifiedCookie(id, value);
          } catch (err) {
            failure = err instanceof ApiError && err.status === 409
              ? err.message : "未收到保存确认，请检查连接及账号状态。";
          }
          setResults(previous => [...previous, { id, error: failure }]);
        }
      } finally {
        setCurrent(undefined);
        await refresh();
      }
    });
  }

  const replaced = preview.filter(id => accounts[id]).map(id => sites[id].name);
  return <section className="cookie-import" aria-label="批量导入 Cookie">
    <div className="cookie-entry">
      <input type="password" ref={input} autoComplete="off" autoCapitalize="none" spellCheck={false}
        disabled={busy} maxLength={maxCookieBundle} aria-label="PC 端复制的全部 Cookie"
        placeholder="粘贴 PC 端复制的全部 Cookie" onChange={e => previewText(e.currentTarget.value)}
        onPaste={e => {
          // Read only a deliberate paste, including on HTTP where clipboard.readText is unavailable.
          e.preventDefault();
          const text = e.clipboardData.getData("text/plain").trim();
          e.currentTarget.value = text.length <= maxCookieBundle && !/[\r\n]/.test(text) ? text : "";
          previewText(e.currentTarget.value);
          if (text && !e.currentTarget.value) setError("内容过长或包含换行，请重新复制完整的单行字符串。");
        }} />
      {(preview.length > 0 || error) && <button type="button" className="muted" aria-label="清空待导入内容"
        disabled={busy} onClick={clear}><X /></button>}
    </div>
    <div className="cookie-feedback" aria-live="polite">
      {error && <small className="error">{error}</small>}
      {preview.length > 0 && <small>将验证{preview.map(id => sites[id].name).join("、")}。
        {replaced.length > 0 && "验证成功后会替换" + replaced.join("、") + "当前使用的账号。"}
        其他平台保持不变。</small>}
      {results.map(({ id, error }) => <small key={id} className={error ? "error" : "imported"}>
        {error ? <CircleAlert /> : <Check />}
        {error ? (error.startsWith(sites[id].name) ? error : sites[id].name + error) : sites[id].name + "已导入并启用"}
      </small>)}
    </div>
    <button type="button" className="secondary" disabled={busy || !preview.length} onClick={submit}>
      {current ? <><LoaderCircle className="spin" />正在验证{sites[current].name}…</>
        : <><ClipboardPaste />一键导入所有 Cookie</>}
    </button>
  </section>;
}
