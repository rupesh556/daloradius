import { useCallback, useEffect, useState } from "react";
import { get, post, setSignedOut, type Me } from "./api";
import { Devices, Users, UserForm } from "./pages/Users";
import { Gate } from "./pages/Gate";
import { Limits, Overview, Sessions } from "./pages/Live";
import { Mine } from "./pages/Mine";
import { Sites } from "./pages/Sites";
import { Alerts, Audit, Reports, StaffPage, System } from "./pages/System";
import { VoucherForm, Vouchers } from "./pages/Vouchers";
import { Icon, Load, Provider, useData, useShell } from "./ui";

export const Logo = () => (
  <div className="logo"><svg viewBox="0 0 34 34" fill="none" stroke="#fff" strokeWidth="3" strokeLinecap="round" aria-hidden="true">
    <path d="M4 14a19 19 0 0 1 26 0M9 20a12 12 0 0 1 16 0" /><circle cx="17" cy="26" r="2.2" fill="#fff" /></svg>Wi-Fi Manager</div>
);

const PAGES: [string, string, string, () => React.ReactNode][] = [
  ["overview", "Overview", "usage.view", () => <Overview />], ["users", "Users", "users.view", () => <Users />],
  ["devices", "Devices and MAC", "devices.view", () => <Devices />], ["sessions", "Live sessions", "sessions.view", () => <Sessions />],
  ["limits", "Data and speed", "usage.view", () => <Limits />], ["sites", "Site control", "sites.view", () => <Sites />],
  ["vouchers", "Guest vouchers", "vouchers.view", () => <Vouchers />], ["reports", "Reports", "reports.export", () => <Reports />],
  ["alerts", "Alerts", "alerts.view", () => <Alerts />], ["audit", "Audit log", "audit.view", () => <Audit />],
  ["system", "System health", "system.view", () => <System />], ["staff", "Panel accounts", "staff.manage", () => <StaffPage />],
];
const ROLE: Record<string, string> = { admin: "Admin", operator: "Operator", readonly: "Read-only" };

const useHash = () => {
  const [h, set] = useState(location.hash.slice(1));
  useEffect(() => { const f = () => { set(location.hash.slice(1)); scrollTo(0, 0); }; addEventListener("hashchange", f); return () => removeEventListener("hashchange", f); }, []);
  return h.split("/")[0];
};

function Panel({ me, signOut }: { me: Me; signOut: () => void }) {
  const { can, drawer, version } = useShell();
  const hash = useHash(), list = PAGES.filter((p) => can(p[2])), page = list.find((p) => p[0] === hash) ?? list[0];
  const alerts = useData<{ unread: number }>("/alerts", 30_000), live = useData<{ items: unknown[] }>("/sessions", 30_000);
  useEffect(() => { document.title = page[1] + " - Wi-Fi Manager"; drawer(null); }, [page[0]]);
  useEffect(() => { if (version) { void alerts.reload(); void live.reload(); } }, [version]);
  useEffect(() => {  // the pages refresh themselves, so the server alone cannot tell that nobody is there
    let last = Date.now();
    const seen = () => { last = Date.now(); }, on = ["pointerdown", "keydown", "wheel", "touchstart"];
    on.forEach((e) => addEventListener(e, seen, { passive: true }));
    const i = setInterval(() => { if (Date.now() - last > 30 * 60_000) signOut(); }, 15_000);
    return () => { clearInterval(i); on.forEach((e) => removeEventListener(e, seen)); };
  }, []);
  const badge: Record<string, number | undefined> = { alerts: alerts.data?.unread, sessions: live.data?.items.length };
  return (
    <div className="app">
      <aside><Logo />
        <nav aria-label="Main">{list.map(([id, name]) => (
          <a key={id} href={"#" + id} className={id === page[0] ? "on" : ""} aria-current={id === page[0] ? "page" : undefined}>
            <Icon n={id} />{name}{badge[id] ? <b className={id === "alerts" ? "r" : ""}>{badge[id]}</b> : null}</a>))}</nav>
        <div className="side">Signed in as<br /><b style={{ color: "#fff" }}>{me.name}</b>, {ROLE[me.role]}<br /><button onClick={signOut}>Sign out</button></div>
      </aside>
      <div><header><h1>{page[1]}</h1>
        {page[0] === "vouchers" ? can("vouchers.edit") && <button className="btn p" onClick={() => drawer(<VoucherForm />)}><Icon n="plus" />New voucher</button>
          : ["overview", "users", "devices"].includes(page[0]) && can("users.edit") && <button className="btn p" onClick={() => drawer(<UserForm />)}><Icon n="plus" />Add user</button>}
        <button className="btn out" onClick={signOut}>Sign out</button></header>
        <main key={page[0]}>{page[3]()}</main></div>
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
  useEffect(() => { setSignedOut(() => setMe(null)); void load(); }, [load]);
  const signOut = async () => { try { await post("/auth/logout"); } catch { /* already signed out */ } setMe(null); };
  if (me === undefined) return <Load q={{ error: err || undefined, reload: load } as { data?: null; error?: string; reload: () => void }}>{() => null}</Load>;
  if (!me || me.step) return <Gate me={me} done={load} signOut={signOut} />;
  return <Provider permissions={me.permissions}>{me.kind === "user" ? <Mine signOut={signOut} /> : <Panel me={me} signOut={signOut} />}</Provider>;
}
