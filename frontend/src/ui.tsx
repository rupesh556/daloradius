import { Component, createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode, useId, type ComponentProps } from "react";
import { ApiError, get, type Errors } from "./api";

const ICONS: Record<string, string> = {
  eye: "M2 12s3.500-7 10-7 10 7 10 7-3.500 7-10 7S2 12 2 12zM12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6z",
  eyex: "M2 12s3.500-7 10-7 10 7 10 7-3.500 7-10 7S2 12 2 12zM12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6zM4 4l16 16",
  overview: "M3 11l9-8 9 8v9a1 1 0 0 1-1 1h-5v-7H9v7H4a1 1 0 0 1-1-1z",
  users: "M9 4a4 4 0 1 0 0 8 4 4 0 0 0 0-8zM2 21c0-4 3-6 7-6s7 2 7 6M16 4a4 4 0 0 1 0 8M18 15c3 .6 4 3 4 6",
  devices: "M9.500 2h5A2.500 2.500 0 0 1 17 4.500v15a2.500 2.500 0 0 1-2.500 2.500h-5A2.500 2.500 0 0 1 7 19.500v-15A2.500 2.500 0 0 1 9.500 2zM11 18h2",
  sessions: "M2 12h4l3-8 5 16 3-8h5",
  vouchers: "M3 7h18v4a2 2 0 0 0 0 4v3H3v-3a2 2 0 0 0 0-4zM14 7v11",
  reports: "M5 21V11M12 21V4M19 21v-7", audit: "M6 3h9l4 4v14H6zM9 12h7M9 16h7",
  system: "M4.500 4h15A1.500 1.500 0 0 1 21 5.500v3a1.500 1.500 0 0 1-1.500 1.500h-15A1.500 1.500 0 0 1 3 8.500v-3A1.500 1.500 0 0 1 4.500 4zM4.500 14h15a1.500 1.500 0 0 1 1.500 1.500v3a1.500 1.500 0 0 1-1.500 1.500h-15A1.500 1.500 0 0 1 3 18.500v-3A1.500 1.500 0 0 1 4.500 14zM7 7h.01M7 17h.01",
  alerts: "M6 17V11a6 6 0 0 1 12 0v6l2 2H4zM10 21h4", staff: "M12 3l8 3v6c0 5-3.500 8-8 9-4.500-1-8-4-8-9V6zM9 12l2 2 4-4",
  help: "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM9.500 9.500a2.500 2.500 0 1 1 3.500 2.300c-.7.3-1 .8-1 1.700M12 17v.01",
  settings: "M4 7h9M19 7h1M4 17h1M11 17h9M16 4.500a2.500 2.500 0 1 0 0 5 2.500 2.500 0 0 0 0-5zM8 14.500a2.500 2.500 0 1 0 0 5 2.500 2.500 0 0 0 0-5z",
  x: "M6 6l12 12M18 6L6 18", plus: "M12 5v14M5 12h14",
};
export const Icon = ({ n }: { n: string }) => (
  <svg className="i" viewBox="0 0 24 24" aria-hidden="true"><path d={ICONS[n]} /></svg>
);

// ---- Formatting ----
export const size = (b: number) =>
  b >= 1e9 ? (b / 1e9).toFixed(1) + " GB" : b >= 1e6 ? Math.round(b / 1e6) + " MB" : b > 0 ? "under 1 MB" : "0 MB";
export const mins = (m: number) => (m >= 60 ? Math.floor(m / 60) + " h " : "") + (m % 60) + " min";
export const since = (at: string) => mins(Math.max(0, Math.floor((Date.now() - +new Date(at)) / 60000)));
export const clock = (at: string) => new Date(at).toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit" });
export const when = (at: string | null) => {
  if (!at) return "Never";
  const d = new Date(at);
  return d.toDateString() === new Date().toDateString() ? "Today, " + clock(at)
    : d.toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" }) + ", " + clock(at);
};
export const day = (iso: string) => new Date(iso + "T00:00").toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" });
const initials = (n: string) => n.split(/\s+/).map((w) => [...w][0] ?? "").join("").slice(0, 2).toUpperCase();

// ---- Small pieces ----
const TONE: Record<string, string> = {
  active: "ok", allowed: "ok", healthy: "ok", online: "ok", accepted: "ok", blocked: "no", down: "no", refused: "no", failed: "no",
  critical: "no", expired: "wa", degraded: "wa", warning: "wa", revoked: "no",
};
const cap = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);
export const Tag = ({ s, tone }: { s: string; tone?: string }) => <span className={`tag ${tone ?? TONE[s.toLowerCase()] ?? ""}`}>{cap(s)}</span>;
export const Who = ({ name, sub, onClick }: { name: string; sub: string; onClick?: () => void }) => {
  const body = <><span className="av" aria-hidden="true">{initials(name)}</span><span><b>{name}</b><small>{sub}</small></span></>;
  return onClick ? <button className="lk who" onClick={onClick}>{body}</button> : <div className="who">{body}</div>;
};
export const Empty = ({ children }: { children: ReactNode }) => <p className="em">{children}</p>;
export function Table({ head, rows, empty }: { head: string[]; rows: { key: string | number; cells: ReactNode[] }[]; empty: string }) {
  if (!rows.length) return <Empty>{empty}</Empty>;
  return (
    <div className="ta"><table>
      <thead><tr>{head.map((h, i) => <th key={i}>{h}</th>)}</tr></thead>
      <tbody>{rows.map((r) => <tr key={r.key}>{r.cells.map((c, i) => <td key={i} data-l={head[i]}>{c}</td>)}</tr>)}</tbody>
    </table></div>
  );
}

export function Bars({ days }: { days: { day: string; bytes: number }[] }) {
  const max = Math.max(...days.map((d) => d.bytes), 1e8);
  return (
    <div className="bars">{days.map((d, i) => (
      <div key={d.day} className={i === days.length - 1 ? "t" : ""}>{(d.bytes / 1e9).toFixed(1)}
        <i style={{ height: (d.bytes / max) * 165 }} />{i === days.length - 1 ? "Today" : new Date(d.day + "T00:00").toLocaleDateString("en-IN", { weekday: "short" })}</div>
    ))}</div>
  );
}

export const Meter = ({ part }: { part: number }) => <u><i style={{ width: Math.min(100, Math.max(0, part * 100)) + "%" }} /></u>;

export function Field({ label, err, hint, children }: { label: string; err?: string; hint?: string; children: ReactNode }) {
  return <label>{label}{children}{err ? <span className="er" role="alert">{err}</span> : hint ? <span className="er w">{hint}</span> : null}</label>;
}

/** A password box with an eye button. `open` lets a form show the password itself, for example a new one. */
export function PasswordField({ label, err, open, ...p }: { label: string; err?: string; open?: number } & ComponentProps<"input">) {
  const id = useId(), [show, set] = useState(false), t = (show ? "Hide" : "Show") + " password";
  useEffect(() => { if (open) set(true); }, [open]);
  return <div className="pwf"><label htmlFor={id}>{label}</label>
    <div><input className="in" id={id} type={show ? "text" : "password"} autoCapitalize="none" autoCorrect="off" spellCheck={false} {...p} />
      <button type="button" className="ey" title={t} aria-label={t} aria-pressed={show} onClick={() => set(!show)}><Icon n={show ? "eye" : "eyex"} /></button></div>
    {err && <span className="er" role="alert">{err}</span>}</div>;
}

export const WifiCert = ({ className }: { className?: string }) => <a className={className} href="/api/v1/wifi-ca.crt" download="wifi-ca.crt">Download Wi-Fi certificate</a>;

// ---- Loading data ----
export function useData<T>(path: string | null, every = 0) {
  const [s, set] = useState<{ path: string | null; data?: T; error?: string }>({ path: null });
  const turn = useRef(0);
  const load = useCallback(async () => {
    if (!path) return;
    const t = ++turn.current;
    try {
      const data = await get<T>(path);
      if (t === turn.current) set({ path, data });
    } catch (e) {
      if (t === turn.current) set((o) => ({ path, data: o.path === path ? o.data : undefined, error: (e as Error).message }));
    }
  }, [path]);
  useEffect(() => {
    void load();
    if (!every) return () => { turn.current++; };
    const i = setInterval(() => { if (!document.hidden) void load(); }, every);
    return () => { clearInterval(i); turn.current++; };
  }, [load, every]);
  return { data: s.data, error: s.error, reload: load };
}

export function Load<T>({ q, children }: { q: { data?: T; error?: string; reload: () => void }; children: (d: T) => ReactNode }) {
  if (q.data === undefined) {
    return q.error ? <div className="em"><p style={{ marginBottom: 14 }}>{q.error}</p><button className="btn" onClick={q.reload}>Try again</button></div>
      : <p className="em" role="status">Loading</p>;
  }
  return <>{q.error && <div className="er2" role="alert">Not up to date. {q.error}</div>}{children(q.data)}</>;
}

/** Waits until typing stops. */
export function useLate<T>(v: T, ms = 250): T {
  const [x, set] = useState(v);
  useEffect(() => { const t = setTimeout(() => set(v), ms); return () => clearTimeout(t); }, [v, ms]);
  return x;
}

/** True while the window is at least this wide. */
export function useWide(px: number) {
  const q = `(min-width:${px}px)`, [on, set] = useState(() => matchMedia(q).matches);
  useEffect(() => { const m = matchMedia(q), f = () => set(m.matches); f(); m.addEventListener("change", f); return () => m.removeEventListener("change", f); }, [q]);
  return on;
}

// ---- Users page layout, kept in this browser ----
export type Layout = "split" | "table";
export const getLayout = (): Layout => { try { return localStorage.getItem("users-layout") === "table" ? "table" : "split"; } catch { return "split"; } };
export const setLayout = (l: Layout) => { try { localStorage.setItem("users-layout", l); return true; } catch { return false; } };

/** If one page fails, the menu and the other pages stay usable instead of the whole screen going blank. */
export class Guard extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() { return { failed: true }; }
  render() {
    return this.state.failed ? <div className="em" role="alert"><p style={{ marginBottom: 14 }}>This page could not be shown. If the software was just updated, the update may not have finished. Run it again on the server, then reload.</p>
      <button className="btn" onClick={() => location.reload()}>Reload</button></div> : this.props.children;
  }
}

// ---- Drawer, confirm, toast ----
interface Ask { title: string; text: string; button: string; run: () => Promise<unknown> }
interface Shell { toast: (t: string) => void; ask: (a: Ask) => void; drawer: (n: ReactNode | null) => void; can: (p: string) => boolean; refresh: () => void; version: number }
const Ctx = createContext<Shell>(null!);
export const useShell = () => useContext(Ctx);

function Dialog({ className, label, onClose, children }: { className: string; label: string; onClose: () => void; children: ReactNode }) {
  const r = useRef<HTMLDialogElement>(null);
  useEffect(() => { r.current?.showModal(); }, []);
  return (
    <dialog ref={r} className={className} aria-label={label} onCancel={(e) => { e.preventDefault(); onClose(); }}
      onMouseDown={(e) => { if (e.target === r.current && className === "dw" && e.clientX < r.current.getBoundingClientRect().left) onClose(); }}>{children}</dialog>
  );
}

export function Provider({ permissions, children }: { permissions: string[]; children: ReactNode }) {
  const [msg, setMsg] = useState(""), [on, setOn] = useState(false), [a, setAsk] = useState<Ask | null>(null);
  const [d, setD] = useState<ReactNode>(null), [busy, setBusy] = useState(false), [version, setV] = useState(0);
  const t = useRef<ReturnType<typeof setTimeout>>(undefined);
  const toast = useCallback((m: string) => { setMsg(m); setOn(true); clearTimeout(t.current); t.current = setTimeout(() => setOn(false), Math.max(2600, m.length * 65)); }, []);
  const go = async () => {
    setBusy(true);
    try { await a!.run(); } catch (e) { toast((e as Error).message); }
    setBusy(false); setAsk(null);
  };
  return (
    <Ctx.Provider value={{ toast, ask: setAsk, drawer: setD, can: (p) => permissions.includes(p), refresh: () => setV((v) => v + 1), version }}>
      {children}
      {d && <Dialog className="dw" label="Details" onClose={() => setD(null)}><Guard>{d}</Guard></Dialog>}
      {a && <Dialog className="cf" label={a.title} onClose={() => setAsk(null)}>
        <h2>{a.title}</h2><p style={{ marginTop: 8, color: "var(--mut)" }}>{a.text}</p>
        <div className="ft"><button className="btn dd" onClick={go} disabled={busy}>{a.button}</button><button className="btn" onClick={() => setAsk(null)}>Cancel</button></div>
      </Dialog>}
      <div className={`ts ${on ? "on" : ""}`} role="status" popover="manual" ref={(e) => { try { if (on) { e?.hidePopover(); e?.showPopover(); } } catch { /* already in that state */ } }} style={{ margin: 0, border: 0, top: "auto", right: "auto" }}>{msg}</div>
    </Ctx.Provider>
  );
}

export function DrawerHead({ children }: { children: ReactNode }) {
  const { drawer } = useShell();
  return <div className="dh">{children}<button className="x" aria-label="Close" onClick={() => drawer(null)}><Icon n="x" /></button></div>;
}

/** Runs a save, puts field errors beside their fields and everything else in a banner. */
export function useSave() {
  const [err, setErr] = useState<Errors>({}), [busy, setBusy] = useState(false);
  const save = async (fn: () => Promise<unknown>) => {
    setBusy(true); setErr({});
    try { await fn(); } catch (e) {
      const x = e as ApiError;
      setErr(x.fields && Object.keys(x.fields).length ? x.fields : { _: x.message });
      setTimeout(() => document.querySelector<HTMLElement>("[role=alert]")?.scrollIntoView({ block: "center" }));
    }
    setBusy(false);
  };
  return { err, busy, save, clear: (k: string) => setErr(({ [k]: _, ...o }) => o) };
}

export function Secret({ id, name }: { id: number; name: string }) {
  const [v, set] = useState<string | null>(null);
  const { toast } = useShell();
  const flip = async () => {
    if (v !== null) return set(null);
    try { set((await get<{ password: string }>(`/users/${id}/password`)).password); } catch (e) { toast((e as Error).message); }
  };
  const t = (v === null ? "Show" : "Hide") + " password";
  return <span className="pw"><span className="mac" style={v ? { whiteSpace: "pre" } : undefined}>{v ?? "••••••••"}</span>
    <button className="ey" title={t} aria-label={`${t} for ${name}`} onClick={flip}><Icon n={v === null ? "eyex" : "eye"} /></button></span>;
}
