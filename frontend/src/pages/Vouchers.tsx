import { useEffect, type FormEvent } from "react";
import { post, type Voucher } from "../api";
import { DrawerHead, Empty, Field, Load, useData, useSave, useShell, when } from "../ui";

const LONG: [number, string][] = [[120, "2 hours"], [480, "8 hours"], [1440, "1 day"], [4320, "3 days"], [10080, "7 days"], [43200, "30 days"]];
const valid = (m: number) => LONG.find((l) => l[0] === m)?.[1] ?? `${m} min`;
const NAME: Record<string, string> = { unused: "Unused", active: "Active", expired: "Expired", revoked: "Revoked", blocked: "Blocked" };

export function Vouchers() {
  const d = useData<Voucher[]>("/vouchers", 30_000), { can, ask, drawer, refresh, toast, version } = useShell();
  useEffect(() => { if (version) void d.reload(); }, [version]);
  const revoke = (v: Voucher, over: boolean) => ask({ title: `${over ? "Remove" : "Revoke"} ${v.username}?`, text: `${over ? "This voucher has ended." : "This voucher stops working now."} It leaves this page and cannot be used or renewed again. The guest report keeps it.`, button: over ? "Remove" : "Revoke", run: async () => { const r = await post<{ warning: string }>(`/vouchers/${v.id}/revoke`); refresh(); toast(r.warning || `${v.username} ${over ? "removed" : "revoked"}`); } });
  return <div className="w"><div className="hd" style={{ alignItems: "center" }}><p className="s">Guests type this username and password in their phone's Wi-Fi settings. The first phone that logs in is tied to the voucher, and time starts then.</p><button className="btn noprint" onClick={() => print()}>Print</button></div>
    <Load q={d}>{(l) => l.length ? <div className="cd">{l.map((v) => { const off = v.status === "expired"; return <div className={`tk ${off ? "off noprint" : ""}`} key={v.id}><span className="s">{NAME[v.status]}, valid {valid(v.valid_minutes)}</span>
      <b className="mac" style={{ marginTop: 10 }}>{v.username}</b><span className="s">Password</span><b className="mac">{v.password ?? "Hidden for your role"}</b>
      {(v.guest_name || v.sponsor) && <span className="s">{[v.guest_name, v.sponsor && `invited by ${v.sponsor}`].filter(Boolean).join(", ")}</span>}
      {v.expires_at && <span className="s" style={{ display: "block" }}>{off ? "Ended" : "Ends"} {when(v.expires_at)}</span>}{can("vouchers.edit") && <div className="ft noprint">{v.status !== "unused" && <button className="btn" onClick={() => drawer(<RenewForm v={v} />)}>Renew</button>}<button className="btn" onClick={() => revoke(v, off)}>{off ? "Remove" : "Revoke"}</button></div>}</div>; })}</div> : <Empty>No vouchers yet. Create one for your next guest.</Empty>}</Load></div>;
}

function RenewForm({ v }: { v: Voucher }) {
  const { drawer, refresh, toast } = useShell(), { err, busy, save } = useSave();
  const go = (e: FormEvent<HTMLFormElement>) => { e.preventDefault(); const valid_minutes = Number(new FormData(e.currentTarget).get("valid"));
    void save(async () => { const r = await post<Voucher>(`/vouchers/${v.id}/renew`, { valid_minutes }); refresh(); drawer(null); toast(`${v.username} renewed. It ends ${when(r.expires_at).toLowerCase()}`); }); };
  return <><DrawerHead><h2>Renew {v.username}</h2></DrawerHead><form onSubmit={go}>{err._ && <div className="er2" role="alert">{err._}</div>}
    <p className="s" style={{ marginBottom: 14 }}>The username, password and phone stay the same. {v.status === "expired" ? "The new time starts now." : "The new time is added after the time that is left."}</p>
    <Length label="Renew for" />
    <div className="ft"><button className="btn p" disabled={busy}>Renew</button><button type="button" className="btn" onClick={() => drawer(null)}>Cancel</button></div></form></>;
}

const Length = ({ label }: { label: string }) => <Field label={label}><select className="in" name="valid" defaultValue="1440">{LONG.map(([m, t]) => <option key={m} value={m}>{t}</option>)}</select></Field>;

export function VoucherForm() {
  const { drawer, refresh, toast } = useShell(), { err, busy, save } = useSave();
  const go = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault(); const f = new FormData(e.currentTarget), n = (k: string) => Number(f.get(k)) || 0;
    const b = { count: n("count") || 1, valid_minutes: n("valid"), guest_name: f.get("guest"), sponsor: f.get("sponsor"), device_limit: n("devices") || 1 };
    void save(async () => { await post("/vouchers", b); refresh(); drawer(null); toast(b.count > 1 ? `${b.count} vouchers created` : "Voucher created"); });
  };
  return <><DrawerHead><h2>New voucher</h2></DrawerHead><form onSubmit={go}>{err._ && <div className="er2" role="alert">{err._}</div>}
    <div className="two"><Field label="How many" err={err.count}><input className="in" name="count" type="number" min="1" max="100" defaultValue="1" /></Field>
      <Length label="Valid for" /></div>
    <Field label="Guest name (optional)" err={err.guest_name}><input className="in" name="guest" maxLength={120} /></Field><Field label="Invited by (optional)" err={err.sponsor}><input className="in" name="sponsor" maxLength={120} /></Field>
    <Field label="Phones per voucher" err={err.device_limit}><input className="in" name="devices" type="number" min="1" max="5" defaultValue="1" /></Field>
    <div className="ft"><button className="btn p" disabled={busy}>Create</button><button type="button" className="btn" onClick={() => drawer(null)}>Cancel</button></div></form></>;
}
