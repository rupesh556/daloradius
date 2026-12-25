import { useEffect, type FormEvent } from "react";
import { post, type Plan, type Voucher } from "../api";
import { DrawerHead, Empty, Field, Load, useData, useSave, useShell, when } from "../ui";

const LONG: [number, string][] = [[120, "2 hours"], [480, "8 hours"], [1440, "1 day"], [4320, "3 days"], [10080, "7 days"], [43200, "30 days"]];
const valid = (m: number) => LONG.find((l) => l[0] === m)?.[1] ?? `${m} min`;
const NAME: Record<string, string> = { unused: "Unused", active: "Active", expired: "Expired", revoked: "Revoked", blocked: "Blocked" };

export function Vouchers() {
  const d = useData<Voucher[]>("/vouchers", 30_000), { can, ask, refresh, toast, version } = useShell();
  useEffect(() => { if (version) void d.reload(); }, [version]);
  const revoke = (v: Voucher) => ask({ title: `Revoke ${v.username}?`, text: "This voucher stops working now and cannot be used again.", button: "Revoke", run: async () => { const r = await post<{ warning: string }>(`/vouchers/${v.id}/revoke`); refresh(); toast(r.warning || `${v.username} revoked`); } });
  return <div className="w"><div className="hd" style={{ alignItems: "center" }}><p className="s">Guests type this username and password in their phone's Wi-Fi settings. The first phone that logs in is tied to the voucher, and time starts then.</p><button className="btn noprint" onClick={() => print()}>Print</button></div>
    <Load q={d}>{(l) => l.length ? <div className="cd">{l.map((v) => { const off = ["expired", "revoked"].includes(v.status); return <div className={`tk ${off ? "off noprint" : ""}`} key={v.id}><span className="s">{NAME[v.status]}, valid {valid(v.valid_minutes)}</span>
      <b className="mac" style={{ marginTop: 10 }}>{v.username}</b><span className="s">Password</span><b className="mac">{v.password ?? "Hidden for your role"}</b>
      {(v.guest_name || v.sponsor) && <span className="s">{[v.guest_name, v.sponsor && `invited by ${v.sponsor}`].filter(Boolean).join(", ")}</span>}
      {v.expires_at && <span className="s" style={{ display: "block" }}>Ends {when(v.expires_at)}</span>}{!off && can("vouchers.edit") && <button className="btn" style={{ display: "flex" }} onClick={() => revoke(v)}>Revoke</button>}</div>; })}</div> : <Empty>No vouchers yet. Create one for your next guest.</Empty>}</Load></div>;
}

export function VoucherForm() {
  const { drawer, refresh, toast } = useShell(), { err, busy, save } = useSave(), plans = useData<Plan[]>("/plans");
  const go = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault(); const f = new FormData(e.currentTarget), n = (k: string) => Number(f.get(k)) || 0;
    const b = { count: n("count") || 1, valid_minutes: n("valid"), guest_name: f.get("guest"), sponsor: f.get("sponsor"), plan_id: n("plan") || null, quota_mb: Math.round(n("quota") * 1000), device_limit: n("devices") || 1 };
    void save(async () => { await post("/vouchers", b); refresh(); drawer(null); toast(b.count > 1 ? `${b.count} vouchers created` : "Voucher created"); });
  };
  return <><DrawerHead><h2>New voucher</h2></DrawerHead><form onSubmit={go}>{err._ && <div className="er2" role="alert">{err._}</div>}
    <div className="two"><Field label="How many" err={err.count}><input className="in" name="count" type="number" min="1" max="100" defaultValue="1" /></Field>
      <Field label="Valid for"><select className="in" name="valid" defaultValue="1440">{LONG.map(([m, t]) => <option key={m} value={m}>{t}</option>)}</select></Field></div>
    <Field label="Guest name (optional)" err={err.guest_name}><input className="in" name="guest" maxLength={120} /></Field><Field label="Invited by (optional)" err={err.sponsor}><input className="in" name="sponsor" maxLength={120} /></Field>
    <Field label="Speed plan"><select className="in" name="plan"><option value="">No limit</option>{plans.data?.filter((p) => p.aruba_role).map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</select></Field>
    <div className="two"><Field label="Data limit in GB (0 for none)" err={err.quota_mb}><input className="in" name="quota" type="number" min="0" step="0.5" defaultValue="0" /></Field><Field label="Phones per voucher" err={err.device_limit}><input className="in" name="devices" type="number" min="1" max="5" defaultValue="1" /></Field></div>
    <div className="ft"><button className="btn p" disabled={busy}>Create</button><button type="button" className="btn" onClick={() => drawer(null)}>Cancel</button></div></form></>;
}
