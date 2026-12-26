import { useEffect, useState, type FormEvent, type ReactNode } from "react";
import { post, type Me } from "../api";
import { Field, useSave, PasswordField, WifiCert } from "../ui";
import { Logo } from "../App";

const Frame = ({ children }: { children: ReactNode }) => (
  <div className="gate"><div><Logo /><p className="big2">Office Wi-Fi, under your control.</p><span className="s" style={{ color: "#cdd3f7" }}>Sign-ins are recorded.</span></div><div>{children}</div></div>
);

function SignIn({ done }: { done: () => void }) {
  const [staff, setStaff] = useState(!location.hash.startsWith("#my"));
  const { err, busy, save } = useSave();
  const go = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    void save(async () => { await post(staff ? "/auth/login" : "/me/login", { username: f.get("u"), password: f.get("p") }); done(); });
  };
  return (
    <form onSubmit={go}><h1 style={{ marginBottom: 8 }}>{staff ? "Sign in" : "My Wi-Fi"}</h1>
      <p className="s" style={{ marginBottom: 24, fontSize: 16 }}>{staff ? "For office administrators and operators." : "Use the same username and password as your phone's Wi-Fi."}</p>
      {err._ && <div className="er2" role="alert">{err._}</div>}
      <Field label="Username"><input className="in" name="u" autoComplete="username" autoCapitalize="none" autoFocus required /></Field>
      <PasswordField label="Password" name="p" autoComplete="current-password" required />
      <div className="ft"><button className="btn p" disabled={busy}>Sign in</button><button type="button" className="btn" onClick={() => setStaff(!staff)}>{staff ? "I am a Wi-Fi user" : "Administrator sign-in"}</button></div>
      <p className="s" style={{ marginTop: 26 }}><WifiCert /><br />For phones that ask for a CA certificate when joining the office Wi-Fi.</p></form>
  );
}

function Code({ enrol, done, signOut }: { enrol: boolean; done: () => void; signOut: () => void }) {
  const [qr, setQr] = useState<{ secret: string; qr: string } | null>(null), [codes, setCodes] = useState<string[]>([]);
  const { err, busy, save } = useSave();
  useEffect(() => { if (enrol) void save(async () => setQr(await post("/auth/totp/start"))); }, [enrol]);
  if (codes.length) return (
    <div className="box"><h1>Save these codes</h1><p style={{ marginTop: 10 }}>If you lose your phone, each code lets you sign in once. Write them down and keep them somewhere safe. They are not shown again.</p>
      <div className="codes">{codes.map((c) => <span key={c}>{c}</span>)}</div><button className="btn p" onClick={done}>I have saved them</button></div>
  );
  return (
    <form onSubmit={(e) => { e.preventDefault(); const code = new FormData(e.currentTarget).get("c"); void save(async () => { const r = await post<{ recovery_codes: string[] }>("/auth/totp", { code }); r.recovery_codes.length ? setCodes(r.recovery_codes) : done(); }); }}>
      <h1>{enrol ? "Set up 2FA" : "Enter your code"}</h1>
      <p style={{ marginTop: 10, marginBottom: 18 }}>{enrol ? "Open an authenticator app on your phone, such as Google Authenticator, and scan this picture." : "Type the 6-digit code from your authenticator app. A recovery code works too."}</p>
      {qr && <><img className="qr" src={qr.qr} alt="QR code for your authenticator app" /><p className="s" style={{ marginBottom: 18, overflowWrap: "anywhere" }}>Cannot scan? Type this key in the app: <b>{qr.secret}</b></p></>}
      {err._ && <div className="er2" role="alert">{err._}</div>}
      <Field label="Code"><input className="in" name="c" autoComplete="one-time-code" autoCapitalize="none" autoFocus required /></Field>
      <div className="ft"><button className="btn p" disabled={busy || (enrol && !qr)}>Continue</button><button type="button" className="btn" onClick={signOut}>Cancel</button></div></form>
  );
}

function OwnPassword({ done, signOut }: { done: () => void; signOut: () => void }) {
  const { err, busy, save } = useSave();
  return (
    <form onSubmit={(e) => { e.preventDefault(); const f = new FormData(e.currentTarget); void save(async () => { await post("/auth/password", { current: f.get("a"), new: f.get("b") }); done(); }); }}>
      <h1>Choose your own password</h1><p style={{ margin: "10px 0 18px" }}>The one you were given works only once. Use 12 characters or more.</p>
      {err._ && <div className="er2" role="alert">{err._}</div>}
      <PasswordField label="Password you were given" err={err.current} name="a" autoComplete="current-password" required />
      <PasswordField label="New password" err={err.new} name="b" autoComplete="new-password" minLength={12} required />
      <div className="ft"><button className="btn p" disabled={busy}>Save password</button><button type="button" className="btn" onClick={signOut}>Cancel</button></div></form>
  );
}

export function Gate({ me, done, signOut }: { me: Me | null; done: () => void; signOut: () => void }) {
  return <Frame>{!me ? <SignIn done={done} /> : me.step === "password" ? <OwnPassword done={done} signOut={signOut} />
    : <Code key={me.step} enrol={me.step === "enrol"} done={done} signOut={signOut} />}</Frame>;
}
