import { useEffect, useRef, useState, type FormEvent } from "react";
import { del, download, post, put, type Device, type Plan, type SiteReport, type User, type UserDetail } from "../api";
import { Bars, DrawerHead, Field, Load, Secret, SiteName, Table, Tag, Who, day, mins, PERIOD, size, useData, useLate, useSave, useShell, when, PasswordField } from "../ui";

const SIZE = 50;

export function Search({ v, set, label }: { v: string; set: (s: string) => void; label: string }) {
  return <input className="in" type="search" aria-label={label} placeholder={label} value={v} onChange={(e) => set(e.target.value)} />;
}
const Pager = ({ page, total, set }: { page: number; total: number; set: (n: number) => void }) => total <= SIZE ? null : (
  <div className="pg"><span className="s">{(page - 1) * SIZE + 1} to {Math.min(total, page * SIZE)} of {total}</span>
    <button className="btn" disabled={page < 2} onClick={() => set(page - 1)}>Previous</button><button className="btn" disabled={page * SIZE >= total} onClick={() => set(page + 1)}>Next</button></div>
);

/** Block, make active, or renew. The warning says when a phone could not be disconnected. */
function useStatus() {
  const { ask, toast, refresh, drawer } = useShell();
  const set = async (u: User, status: string) => {
    const r = await post<User>(`/users/${u.id}/status`, { status });
    refresh();
    toast(r.warning ? `${u.full_name} is blocked, but is still connected. ${r.warning}.` : status === "blocked" ? `${u.full_name} blocked` : `${u.full_name} is active`);
  };
  return (u: User) => {
    if (u.status === "expired") return drawer(<Renew u={u} />);
    if (u.status === "blocked") return void set(u, "active").catch((e) => toast(e.message));
    ask({ title: `Block ${u.full_name}?`, text: "Their Wi-Fi stops now and they cannot log in until you make them active again.", button: "Block user", run: () => set(u, "blocked") });
  };
}

function Renew({ u }: { u: User }) {
  const { drawer, refresh, toast } = useShell(), { err, busy, save } = useSave();
  return <><DrawerHead><h2>Renew {u.full_name}</h2></DrawerHead>
    <form onSubmit={(e) => { e.preventDefault(); const d = new FormData(e.currentTarget).get("d"); void save(async () => { await post(`/users/${u.id}/status`, { status: "active", expires_on: d || null }); refresh(); drawer(null); toast(`${u.full_name} is active`); }); }}>
      {err._ && <div className="er2" role="alert">{err._}</div>}
      <Field label="New expiry date (leave empty for no expiry)" err={err.expires_on}><input className="in" type="date" name="d" /></Field>
      <div className="ft"><button className="btn p" disabled={busy}>Renew</button><button type="button" className="btn" onClick={() => drawer(null)}>Cancel</button></div></form></>;
}

const StatusPick = ({ u, pick }: { u: User; pick: (u: User) => void }) => (
  <select className={`tag ${{ active: "ok", blocked: "no", expired: "wa" }[u.status]}`} aria-label={`Status of ${u.full_name}`} value={u.status} onChange={() => pick(u)}>
    {(u.status === "expired" ? ["expired", "active"] : ["active", "blocked"]).map((o) => <option key={o} value={o}>{o[0].toUpperCase() + o.slice(1)}</option>)}</select>
);

export function Users() {
  const [q, setQ] = useState(""), [st, setSt] = useState(""), [page, setPage] = useState(1), late = useLate(q);
  const { can, drawer, version } = useShell(), pick = useStatus();
  const d = useData<{ total: number; items: User[] }>(`/users?${new URLSearchParams({ q: late, status: st, page: String(page), size: String(SIZE) })}`, 60_000);
  useEffect(() => { if (version) void d.reload(); }, [version]);
  const pass = can("users.password");
  return <div className="w"><div className="bar"><Search v={q} set={(s) => { setQ(s); setPage(1); }} label="Search name, MAC, department or team" />
    <select className="in" aria-label="Status" value={st} onChange={(e) => { setSt(e.target.value); setPage(1); }}><option value="">All statuses</option><option value="active">Active</option><option value="blocked">Blocked</option><option value="expired">Expired</option></select>
    {can("users.import") && <button className="btn" onClick={() => drawer(<Import />)}>Import from Excel</button>}</div>
    <Load q={d}>{(x) => <><Table head={["Full name", "Team", "Department", "MAC address", "Used today", "Status", ...(pass ? ["Password"] : []), ""]}
      empty={late || st ? "Nothing matches. Clear the search or change the filter." : "No users yet. Add the first one, or import a list from Excel."}
      rows={x.items.map((u) => ({ key: u.id, cells: [<Who name={u.full_name} sub={u.username} onClick={() => drawer(<Details id={u.id} />)} />, u.team || "Not set", u.department,
        <span className="mac">{u.devices[0]?.mac ?? "None"}{u.devices.length > 1 && ` +${u.devices.length - 1}`}</span>, <span className="mac">{size(u.used_today)}</span>,
        can("users.block") ? <StatusPick u={u} pick={pick} /> : <Tag s={u.status} />, ...(pass ? [<Secret id={u.id} name={u.full_name} />] : []),
        <button className="btn" onClick={() => drawer(<Details id={u.id} />)}>{can("users.edit") ? "Manage" : "View"}</button>] }))} />
      <Pager page={page} total={x.total} set={setPage} /></>}</Load></div>;
}

export function Devices() {
  const [q, setQ] = useState(""), [page, setPage] = useState(1), late = useLate(q), { can, drawer, version, refresh, toast, ask } = useShell();
  const d = useData<{ total: number; items: User[] }>(`/users?${new URLSearchParams({ q: late, page: String(page), size: String(SIZE) })}`);
  useEffect(() => { if (version) void d.reload(); }, [version]);
  const block = async (x: Device) => { const r = await post<{ warning: string }>(`/devices/${x.id}/block`, { blocked: !x.blocked }); refresh(); toast(r.warning || (x.blocked ? "Device allowed" : "Device blocked")); };
  return <div className="w"><p className="s" style={{ marginBottom: 14 }}>Each user can connect only from the MAC address saved here.</p>
    <div className="bar"><Search v={q} set={(s) => { setQ(s); setPage(1); }} label="Search MAC, owner or username" /></div>
    <Load q={d}>{(x) => <><Table head={["Owner", "Device", "MAC address", "Last seen", "Wi-Fi access", ""]} empty={late ? "Nothing matches. Clear the search." : "No devices yet. Add a user first."}
      rows={x.items.flatMap((u) => u.devices.map((v) => ({ key: v.id, cells: [<Who name={u.full_name} sub={u.username} onClick={() => drawer(<Details id={u.id} />)} />, v.label || "Not named", <span className="mac">{v.mac}</span>, when(v.last_seen_at),
        <Tag s={v.blocked || u.status === "blocked" ? "blocked" : u.status === "expired" ? "expired" : "allowed"} />,
        can("devices.edit") ? <span style={{ display: "inline-flex", gap: 8 }}><button className="btn" onClick={() => drawer(<DeviceForm d={v} owner={u} />)}>Change MAC</button>
          <button className={`btn ${v.blocked ? "" : "d"}`} onClick={() => v.blocked ? void block(v).catch((e) => toast(e.message)) : ask({ title: "Block this device?", text: `${u.full_name}'s ${v.label || v.mac} stops working on the Wi-Fi now.`, button: "Block device", run: () => block(v) })}>{v.blocked ? "Allow" : "Block"}</button></span> : null] })))} />
      <Pager page={page} total={x.total} set={setPage} /></>}</Load></div>;
}

const macHint = (v: string) => {
  const h = v.replace(/[^0-9a-f]/gi, "");
  return h.length === 12 && parseInt(h.slice(0, 2), 16) & 2 ? 'This looks like a private MAC that can change. Ask the user to choose "Use device MAC" on the phone.' : undefined;
};

function DeviceForm({ d, owner }: { d?: Device; owner: User }) {
  const { drawer, refresh, toast } = useShell(), { err, busy, save, clear } = useSave(), [mac, setMac] = useState(d?.mac ?? "");
  const go = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const b = { mac, label: new FormData(e.currentTarget).get("l") };
    void save(async () => { const r = await (d ? put<{ warning?: string }>(`/devices/${d.id}`, b) : post<{ warning?: string }>(`/users/${owner.id}/devices`, b)); refresh(); drawer(<Details id={owner.id} />); toast(r.warning || "Saved"); });
  };
  return <><DrawerHead><h2>{d ? "Change MAC" : "Add device"}</h2></DrawerHead><p style={{ marginBottom: 18 }}>For {owner.full_name}</p>
    <form onSubmit={go}>{err._ && <div className="er2" role="alert">{err._}</div>}
      <Field label="MAC address" err={err.mac} hint={macHint(mac)}><input className="in mac" value={mac} onChange={(e) => { setMac(e.target.value); clear("mac"); }} placeholder="A4:5E:60:12:8B:3F" autoFocus /></Field>
      <Field label="Device name (optional)"><input className="in" name="l" defaultValue={d?.label} placeholder="Android phone" maxLength={80} /></Field>
      <div className="ft"><button className="btn p" disabled={busy}>Save</button><button type="button" className="btn" onClick={() => drawer(<Details id={owner.id} />)}>Cancel</button></div></form></>;
}

export function Details({ id }: { id: number }) {
  const { can, drawer, ask, toast, refresh, version } = useShell(), pick = useStatus();
  const d = useData<UserDetail>(`/users/${id}`), sites = useData<SiteReport>(`/sites/users/${id}`);
  useEffect(() => { if (version) void d.reload(); }, [version]);
  const act = (p: Promise<{ warning?: string }>, ok: string) => p.then((r) => { refresh(); toast(r.warning || ok); });
  return <Load q={d}>{(u) => <><DrawerHead><Who name={u.full_name} sub={u.username} /></DrawerHead>
    <Tag s={u.status} /> <Tag s={u.online ? "online" : "offline"} />
    <dl>{can("users.password") && <><dt>Password</dt><dd><Secret id={u.id} name={u.full_name} /></dd></>}
      <dt>Team</dt><dd>{u.team || "Not set"}</dd><dt>Department</dt><dd>{u.department}</dd><dt>Description</dt><dd>{u.description || "None"}</dd>
      <dt>Speed plan</dt><dd>{u.plan}</dd><dt>Data limit</dt><dd>{u.quota_mb ? `${size(u.quota_used)} of ${size(u.quota_mb * 1e6)} ${PERIOD[u.quota_period]}` : "No limit"}</dd>
      <dt>Starts</dt><dd>{u.starts_on ? day(u.starts_on) : "Now"}</dd><dt>Expiry</dt><dd>{u.expires_on ? day(u.expires_on) : "None"}</dd></dl>
    <div className="ft" style={{ marginTop: 0 }}>{can("users.edit") && <button className="btn p" onClick={() => drawer(<UserForm u={u} />)}>Edit user</button>}
      {can("users.block") && <button className={`btn ${u.status === "active" ? "d" : ""}`} onClick={() => pick(u)}>{u.status === "active" ? "Block user" : u.status === "expired" ? "Renew" : "Make active"}</button>}
      {can("users.edit") && u.quota_mb > 0 && <button className="btn" onClick={() => ask({ title: "Start the data limit again?", text: `${u.full_name} gets the full limit again for this period. Past usage stays in reports.`, button: "Start again", run: () => act(post(`/users/${id}/quota`, { action: "reset" }), "Data limit started again") })}>Reset data limit</button>}</div>
    <h2 style={{ margin: "28px 0 4px" }}>Devices</h2>
    {u.devices.map((v) => <div className="li" key={v.id}><div><b className="mac">{v.mac}</b><small>{v.label || "Not named"}, last seen {when(v.last_seen_at).toLowerCase()}</small></div>
      {v.blocked && <Tag s="blocked" />}{can("devices.edit") && <><button className="btn" onClick={() => drawer(<DeviceForm d={v} owner={u} />)}>Change</button>
        <button className="x" aria-label={`Remove ${v.mac}`} onClick={() => ask({ title: "Remove this device?", text: `${v.mac} can no longer connect.`, button: "Remove device", run: () => act(del(`/devices/${v.id}`), "Device removed") })}>×</button></>}</div>)}
    {!u.devices.length && <p className="s">No device, so this user cannot connect.</p>}
    {can("devices.edit") && u.devices.length < u.device_limit && <button className="btn" style={{ marginTop: 10 }} onClick={() => drawer(<DeviceForm owner={u} />)}>Add device</button>}
    <h2 style={{ margin: "28px 0 12px" }}>Last 7 days (GB)</h2><Bars days={u.history} />
    <div className="hd" style={{ margin: "24px 0 4px", alignItems: "center" }}><h2>Sites used today</h2><a className="btn" href={`#sites/${id}`}>Control sites</a></div>
    {sites.data?.used.slice(0, 8).map((s) => <div className="li" key={s.site}><SiteName {...s} /><span style={{ textAlign: "right" }}><b style={{ fontWeight: 600 }}>{mins(s.minutes)}</b><small>{size(s.bytes)}</small></span><Tag s={s.blocked ? "blocked" : "allowed"} /></div>)}
    {sites.data && !sites.data.used.length && <p className="s">{sites.data.collecting ? "No visits recorded today." : "Site control is not collecting yet. See System health."}</p>}
    <h2 style={{ margin: "28px 0 4px" }}>Last logins</h2>
    {u.logins.map((l, i) => <div className="li" key={i}><div>{when(l.at)}<small className="mac">{l.mac}</small></div><Tag s={l.ok ? "accepted" : l.reason} tone={l.ok ? "ok" : "no"} /></div>)}
    {!u.logins.length && <p className="s">Never logged in.</p>}
    {can("users.delete") && <div className="ft" style={{ marginTop: 32 }}><button className="btn d" onClick={() => ask({ title: `Remove ${u.full_name}?`, text: "Their Wi-Fi stops now and the account goes away. Past usage and logs stay in reports.", button: "Remove user", run: async () => { const r = await del<{ warning: string }>(`/users/${id}`); drawer(null); refresh(); toast(r.warning || `${u.full_name} removed`); } })}>Remove user</button></div>}
  </>}</Load>;
}

/** Easy to read out and type on a phone: small letters and numbers, without look-alikes such as l and 1. */
function newPassword(): string {
  const set = "abcdefghjkmnpqrstuvwxyz23456789", c = [...crypto.getRandomValues(new Uint32Array(12))].map((n) => set[n % set.length]).join("");
  return `${c.slice(0, 4)}-${c.slice(4, 8)}-${c.slice(8)}`;
}

export function UserForm({ u }: { u?: UserDetail }) {
  const { drawer, refresh, toast } = useShell(), { err, busy, save, clear } = useSave();
  const plans = useData<Plan[]>("/plans"), opt = useData<{ teams: string[]; departments: string[] }>("/users/options");
  const [mac, setMac] = useState(""), [made, setMade] = useState(0), pw = useRef<HTMLInputElement>(null);
  const generate = () => { pw.current!.value = newPassword(); setMade(made + 1); clear("password"); };
  const copy = () => { const v = pw.current!.value; if (!v) return toast("There is no password to copy yet"); navigator.clipboard.writeText(v).then(() => toast("Password copied"), () => { pw.current!.select(); toast("Press Ctrl and C to copy"); }); };
  const unl = plans.data?.find((p) => !p.down_kbps && !p.up_kbps)?.id;
  const go = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const f = new FormData(e.currentTarget), s = (k: string) => String(f.get(k) ?? "").trim();
    const b = { full_name: s("full_name"), username: s("username"), password: String(f.get("password") || "") || null, team: s("team"), department: s("department"), description: s("description"),
      mac: u ? null : mac, device_label: s("device_label"), plan_id: Number(s("plan_id")) || null, quota_mb: Math.round((Number(s("quota")) || 0) * 1000), quota_period: s("quota_period"), quota_action: s("quota_action"),
      device_limit: Number(s("device_limit")) || 1, starts_on: s("starts_on") || null, expires_on: s("expires_on") || null };
    void save(async () => {
      const r = await (u ? put<User>(`/users/${u.id}`, b) : post<User>("/users", b));
      refresh(); drawer(null); toast(r.warning ? `Saved, but the phone is still connected with the old settings. ${r.warning}.` : u ? "Changes saved" : `${b.full_name} added`);
      if (!u && location.hash !== "#users") location.hash = "users";
    });
  };
  if (!plans.data) return <Load q={plans}>{() => null}</Load>;
  return <><DrawerHead><h2>{u ? `Edit ${u.full_name}` : "Add user"}</h2></DrawerHead>
    <form onSubmit={go} noValidate onChange={(e) => clear((e.target as unknown as HTMLInputElement).name)}>{err._ && <div className="er2" role="alert">{err._}</div>}
      <Field label="Full name" err={err.full_name}><input className="in" name="full_name" defaultValue={u?.full_name} maxLength={120} /></Field>
      <Field label="Wi-Fi username" err={err.username}><input className="in" name="username" autoCapitalize="none" autoComplete="off" defaultValue={u?.username} maxLength={32} /></Field>
      <PasswordField label={u ? "New Wi-Fi password (leave empty to keep the current one)" : "Wi-Fi password"} err={err.password} ref={pw} name="password" open={made} autoComplete="new-password" maxLength={64} />
      <div style={{ display: "flex", flexWrap: "wrap", gap: 10, alignItems: "center", margin: "-4px 0 15px" }}>
        <button type="button" className="btn" onClick={generate}>Generate password</button><button type="button" className="btn" onClick={copy}>Copy</button></div>
      <div className="two"><Field label="Team" err={err.team}><input className="in" name="team" list="lt" defaultValue={u?.team} /></Field><Field label="Department" err={err.department}><input className="in" name="department" list="ld" defaultValue={u?.department} /></Field></div>
      <datalist id="lt">{opt.data?.teams.map((t) => <option key={t} value={t} />)}</datalist><datalist id="ld">{opt.data?.departments.map((t) => <option key={t} value={t} />)}</datalist>
      <Field label="Description (optional)" err={err.description}><textarea className="in" name="description" rows={3} maxLength={300} defaultValue={u?.description} /></Field>
      {!u && <><Field label="MAC address" err={err.mac} hint={macHint(mac)}><input className="in mac" name="mac" placeholder="A4:5E:60:12:8B:3F" value={mac} onChange={(e) => setMac(e.target.value)} /></Field>
        <Field label="Device name (optional)"><input className="in" name="device_label" placeholder="Android phone" maxLength={80} /></Field></>}
      <Field label="Speed plan" err={err.plan_id}><select className="in" name="plan_id" defaultValue={u ? u.plan_id ?? "" : unl}>{(!unl || (u && !u.plan_id)) && <option value="">No limit</option>}{plans.data.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</select></Field>
      <div className="two"><Field label="Data limit in GB (0 for none)" err={err.quota_mb}><input className="in" name="quota" type="number" min="0" step="0.5" defaultValue={u ? u.quota_mb / 1000 : 0} /></Field>
        <Field label="Counted"><select className="in" name="quota_period" defaultValue={u?.quota_period ?? "day"}>{Object.entries(PERIOD).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></Field></div>
      <Field label="When the data limit is reached"><select className="in" name="quota_action" defaultValue={u?.quota_action ?? "block"}><option value="block">Stop the Wi-Fi until the next period</option><option value="notify">Only send an alert</option></select></Field>
      <div className="two"><Field label="Start date (optional)" err={err.starts_on}><input className="in" name="starts_on" type="date" defaultValue={u?.starts_on ?? ""} /></Field><Field label="Expiry date (optional)" err={err.expires_on}><input className="in" name="expires_on" type="date" defaultValue={u?.expires_on ?? ""} /></Field></div>
      <Field label="How many devices" err={err.device_limit}><input className="in" name="device_limit" type="number" min="1" max="10" defaultValue={u?.device_limit ?? 1} /></Field>
      <div className="ft"><button className="btn p" disabled={busy}>{u ? "Save changes" : "Add user"}</button><button type="button" className="btn" onClick={() => u ? drawer(<Details id={u.id} />) : drawer(null)}>Cancel</button></div></form></>;
}

interface Result { ready: number; added: number; errors: { row: number; errors: string[] }[]; preview: { full_name: string; username: string; department: string; mac: string }[] }
function Import() {
  const { drawer, refresh, toast } = useShell(), { err, busy, save } = useSave(), [r, setR] = useState<Result | null>(null), file = useRef<File | null>(null);
  const send = (commit: boolean) => save(async () => {
    const f = new FormData(); f.append("file", file.current!);
    const x = await post<Result>(`/users-import?commit=${commit}`, f);
    if (x.added) { refresh(); drawer(null); toast(`${x.added} users added`); } else setR(x);
  });
  return <><DrawerHead><h2>Import from Excel</h2></DrawerHead>
    <p>Fill the template, one user on each row, then choose the file here. Nothing is added until you confirm.</p>
    <div className="ft"><button className="btn" onClick={() => void download("/users-import/template").catch((e) => toast(e.message))}>Download template</button></div>
    <div style={{ height: 22 }} />{err._ && <div className="er2" role="alert">{err._}</div>}
    <Field label="Excel file (.xlsx)"><input className="in" style={{ padding: 9 }} type="file" accept=".xlsx" onChange={(e) => { file.current = e.target.files?.[0] ?? null; setR(null); if (file.current) void send(false); }} /></Field>
    {r && (r.errors.length ? <><div className="er2" role="alert">{r.errors.length} rows have mistakes. Correct them in Excel and choose the file again. Nothing was added.</div>
      {r.errors.slice(0, 100).map((x) => <div className="li" key={x.row} style={{ alignItems: "flex-start" }}><b>Row {x.row}</b><div>{x.errors.map((m) => <small key={m} style={{ display: "block" }}>{m}</small>)}</div></div>)}</>
      : <><h2>{r.ready} users are ready</h2>{r.preview.map((p) => <div className="li" key={p.username}><div><b>{p.full_name}</b><small>{p.username}, {p.department}</small></div><span className="mac">{p.mac}</span></div>)}
        {r.ready > r.preview.length && <p className="s">and {r.ready - r.preview.length} more</p>}<div className="ft"><button className="btn p" disabled={busy || !r.ready} onClick={() => void send(true)}>Add {r.ready} users</button></div></>)}</>;
}
