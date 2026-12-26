import { useEffect, useState, type FormEvent } from "react";
import { del, post, put } from "../api";
import { DrawerHead, Empty, Field, Load, WifiCert, useData, useSave, useShell, when } from "../ui";
import { Search } from "./Users";

interface Note { id: number; title: string; body: string; updated_by: string; updated_at: string }

export function Help() {
  const d = useData<{ wifi_name: string; notes: Note[] }>("/help"), { can, drawer, ask, refresh, toast, version } = useShell(), [q, setQ] = useState("");
  useEffect(() => { if (version) void d.reload(); }, [version]);
  const words = q.toLowerCase().split(/\s+/).filter(Boolean);
  return <div className="w"><Load q={d}>{(x) => {
    const list = x.notes.filter((n) => words.every((w) => `${n.title} ${n.body}`.toLowerCase().includes(w)));
    return <><div className="cd" style={{ marginBottom: 26 }}><div className="c"><h3>Wi-Fi certificate</h3><p className="s" style={{ margin: "4px 0 16px" }}>For phones that ask for a CA certificate. It holds no password, so it is safe to send.</p><WifiCert className="btn" /></div>
        <div className="c"><h3>Phone settings</h3><dl style={{ margin: "8px 0 0" }}><dt>EAP method</dt><dd>PEAP</dd><dt>Phase 2</dt><dd>MSCHAPV2</dd><dt>Domain</dt><dd>{x.wifi_name || "Not set"}</dd><dt>MAC type</dt><dd>Device MAC</dd></dl></div></div>
      <div className="bar"><Search v={q} set={setQ} label="Search a problem, such as certificate or password" /></div>
      {list.map((n) => <details className="note" key={n.id}><summary>{n.title}</summary><div className="tx">{n.body}</div>
        <div className="ft" style={{ alignItems: "center", margin: "14px 0 0" }}>{can("help.edit") && <><button className="btn" onClick={() => drawer(<NoteForm n={n} />)}>Edit</button>
          <button className="btn d" onClick={() => ask({ title: "Remove this note?", text: n.title, button: "Remove", run: async () => { await del(`/help/${n.id}`); refresh(); toast("Note removed"); } })}>Remove</button></>}
          {n.updated_by && <span className="s">Changed by {n.updated_by}, {when(n.updated_at).toLowerCase()}</span>}</div></details>)}
      {!list.length && <Empty>{q ? "Nothing matches. Try another word." : "No notes yet. Write the first problem and its solution."}</Empty>}</>;
  }}</Load></div>;
}

export function NoteForm({ n }: { n?: Note }) {
  const { drawer, refresh, toast } = useShell(), { err, busy, save } = useSave();
  const go = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault(); const f = new FormData(e.currentTarget), b = { title: f.get("title"), body: f.get("body") };
    void save(async () => { await (n ? put(`/help/${n.id}`, b) : post("/help", b)); refresh(); drawer(null); toast(n ? "Note saved" : "Note added"); });
  };
  return <><DrawerHead><h2>{n ? "Edit note" : "Add note"}</h2></DrawerHead><form onSubmit={go}>{err._ && <div className="er2" role="alert">{err._}</div>}
    <Field label="Problem" err={err.title}><input className="in" name="title" defaultValue={n?.title} placeholder="Phone connects but there is no internet" maxLength={120} /></Field>
    <Field label="What to do" err={err.body}><textarea className="in" name="body" rows={14} defaultValue={n?.body} maxLength={10000} /></Field>
    <p className="s">Everyone who can open this panel can read it, so do not write passwords here.</p>
    <div className="ft"><button className="btn p" disabled={busy}>Save</button><button type="button" className="btn" onClick={() => drawer(null)}>Cancel</button></div></form></>;
}
