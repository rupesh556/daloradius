import { useCallback, useEffect, useRef, useState } from "react";
import { get, post, setSignedOut, type Me } from "./api";
import { Search, Users, UserForm } from "./pages/Users";
import { Gate } from "./pages/Gate";
import { Help, NoteForm } from "./pages/Help";
import { Overview } from "./pages/Live";
import { Mine } from "./pages/Mine";
import { Activity, Reports, Settings } from "./pages/System";
import { Analytics } from "./pages/Analytics";
import { Sites } from "./pages/Sites";
import { VoucherForm, Vouchers } from "./pages/Vouchers";
import { ThemeButton } from "./theme";
import { Guard, Icon, Load, Provider, useData, useShell, when } from "./ui";

export const Logo = () => (
  <div className="logo"><svg viewBox="0 0 34 34" fill="none" stroke="currentColor" strokeWidth="3" strokeLinecap="round" aria-hidden="true">
    <path d="M4 14a19 19 0 0 1 26 0M9 20a12 12 0 0 1 16 0" /><circle cx="17" cy="26" r="2.2" fill="currentColor" /></svg>Wi-Fi Manager</div>
);

const PAGES: [string, string, string, () => React.ReactNode][] = [
  ["overview", "Overview", "usage.view", () => <Overview />], ["users", "Users", "users.view", () => <Users />],
  ["sites", "Site block", "users.block", () => <Sites />], ["analytics", "Data analytics", "usage.view", () => <Analytics />],
  ["vouchers", "Guest vouchers", "vouchers.view", () => <Vouchers />], ["reports", "Reports", "reports.export", () => <Reports />],
  ["activity", "Activity", "alerts.view", () => <Activity />],
  ["help", "Help desk", "help.view", () => <Help />], ["settings", "Settings", "system.view", () => <Settings />],
];
const GROUPS: [string, string[]][] = [["Daily", ["overview", "users", "sites", "vouchers"]], ["Records", ["analytics", "reports", "activity"]], ["Support", ["help", "settings"]]];
const ROLE: Record<string, string> = { admin: "Admin", operator: "Operator", readonly: "Read-only" };

const useHash = () => {
  const [h, set] = useState(location.hash.slice(1));
  useEffect(() => { const f = () => { set(location.hash.slice(1)); scrollTo(0, 0); }; addEventListener("hashchange", f); return () => removeEventListener("hashchange", f); }, []);
  const id = h.split("/")[0];
  // Earlier addresses of pages that moved.
  return ({ system: "settings", staff: "settings", alerts: "activity", audit: "activity", sessions: "overview" } as Record<string, string>)[id] ?? id;
};

/** The search in the Overview header. Enter opens the Users page with this text. */
function Find() {
  const [q, set] = useState("");
  return <form className="find" role="search" onSubmit={(e) => { e.preventDefault(); if (q.trim()) location.hash = "users/" + encodeURIComponent(q.trim()); }}><Search v={q} set={set} label="Search user or MAC" /></form>;
}

interface Alert { id: number; at: string; severity: string; message: string; read: boolean }

/** The bell in the header: a count, the newest alerts, and a short message when a new one comes in. */
function Bell({ q }: { q: ReturnType<typeof useData<{ unread: number; items: Alert[] }>> }) {
  const { can, refresh, toast } = useShell(), box = useRef<HTMLDivElement>(null), newest = useRef<number | null>(null);
  const items = q.data?.items ?? [], n = q.data?.unread ?? 0;
  useEffect(() => {
    if (!q.data) return;
    const top = items[0]?.id ?? 0;
    if (newest.current !== null && top > newest.current) toast(`New alert: ${items[0].message}`);
    newest.current = top;
  }, [q.data]);
  const read = () => void post("/alerts/read").then(refresh, (e) => toast(e.message));
  return <><button className="bell" popoverTarget="bell" title="Alerts" aria-label={n ? `Alerts, ${n} new` : "Alerts, none new"}><Icon n="alerts" />{n > 0 && <b>{n > 99 ? "99+" : n}</b>}</button>
    <div id="bell" popover="auto" ref={box} role="dialog" aria-label="Alerts">
      <div className="hd" style={{ alignItems: "center", margin: 0 }}><h2>Alerts</h2>{n > 0 && can("alerts.edit") && <button className="btn" onClick={read}>Mark all as read</button>}</div>
      {items.slice(0, 5).map((a) => <div className={a.read ? "li" : "li new"} key={a.id}><div><span>{a.message}</span><small>{when(a.at)}</small></div></div>)}
      {!items.length && <p className="s" style={{ margin: "12px 0" }}>No alerts yet.</p>}
      <a className="btn" href="#activity" onClick={() => box.current?.hidePopover()}>See all alerts</a></div></>;
}

function Panel({ me, signOut }: { me: Me; signOut: () => void }) {
  const { can, drawer, version } = useShell();
  const hash = useHash(), list = PAGES.filter((p) => can(p[2])), page = list.find((p) => p[0] === hash) ?? list[0];
  const alerts = useData<{ unread: number; items: Alert[] }>("/alerts", 30_000);
  useEffect(() => { document.title = page[1] + " - Wi-Fi Manager"; drawer(null); }, [page[0]]);
  useEffect(() => { if (version) void alerts.reload(); }, [version]);
  useEffect(() => {  // the pages refresh themselves, so the server alone cannot tell that nobody is there
    let last = Date.now();
    const seen = () => { last = Date.now(); }, on = ["pointerdown", "keydown", "wheel", "touchstart"];
    on.forEach((e) => addEventListener(e, seen, { passive: true }));
    const i = setInterval(() => { if (Date.now() - last > 30 * 60_000) signOut(); }, 15_000);
    return () => { clearInterval(i); on.forEach((e) => removeEventListener(e, seen)); };
  }, []);
  const badge: Record<string, number | undefined> = { activity: alerts.data?.unread };
  return (
    <div className="app">
      <aside><Logo />
        <nav aria-label="Main">{GROUPS.map(([g, ids]) => ({ g, in: list.filter((p) => ids.includes(p[0])) })).filter((x) => x.in.length).map((x) => <div role="group" aria-label={x.g} key={x.g}><h2>{x.g}</h2>{x.in.map(([id, name]) => (
          <a key={id} href={"#" + id} className={id === page[0] ? "on" : ""} aria-current={id === page[0] ? "page" : undefined}>
            <Icon n={id} />{name}{badge[id] ? <b className="r">{badge[id]}</b> : null}</a>))}</div>)}</nav>
        <div className="side">Signed in as<br /><b style={{ color: "#fff" }}>{me.name}</b>, {ROLE[me.role]}<br /><button onClick={signOut}>Sign out</button></div>
      </aside>
      <div><header><h1>{page[1]}</h1>
        {page[0] === "overview" && can("users.view") && <Find />}
        <ThemeButton />
        {can("alerts.view") && <Bell q={alerts} />}
        {page[0] === "vouchers" ? can("vouchers.edit") && <button className="btn p" onClick={() => drawer(<VoucherForm />)}><Icon n="plus" />New voucher</button>
          : page[0] === "help" ? can("help.edit") && <button className="btn p" onClick={() => drawer(<NoteForm />)}><Icon n="plus" />Add note</button>
          : page[0] === "users" && can("users.edit") && <button className="btn p" onClick={() => drawer(<UserForm />)}><Icon n="plus" />Add user</button>}
        <button className="btn out" onClick={signOut}>Sign out</button></header>
        <main key={page[0]}><Guard>{page[3]()}</Guard></main></div>
    </div>
  );
}

export function App() {
  const [me, setMe] = useState<Me | null | undefined>(undefined), [err, setErr] = useState("");
  const load = useCallback(async () => {
    try { setMe(await get<Me>("/auth/me")); setErr(""); } catch (e) {
      if ((e as { status: number }).status === 401) { setMe(null); setErr(""); } else setErr((e as Error).message);
    }
  }, []);
  useEffect(() => { setSignedOut(() => setMe(null)); void load(); addEventListener("me", load); return () => removeEventListener("me", load); }, [load]);
  const signOut = async () => { try { await post("/auth/logout"); } catch { /* already signed out */ } setMe(null); };
  if (me === undefined) return <Load q={{ error: err || undefined, reload: load } as { data?: null; error?: string; reload: () => void }}>{() => null}</Load>;
  if (!me || me.step) return <Gate me={me} done={load} signOut={signOut} />;
  return <Provider permissions={me.permissions}>{me.kind === "user" ? <Mine signOut={signOut} /> : <Panel me={me} signOut={signOut} />}</Provider>;
}
