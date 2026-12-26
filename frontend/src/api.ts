export type Errors = Record<string, string>;

export class ApiError extends Error {
  constructor(public status: number, message: string, public fields: Errors = {}) {
    super(message);
  }
}

let onSignedOut = () => {};
export const setSignedOut = (f: () => void) => { onSignedOut = f; };

async function call(method: string, path: string, body?: unknown): Promise<Response> {
  const form = body instanceof FormData;
  let r: Response;
  try {
    r = await fetch("/api/v1" + path, {
      method, credentials: "same-origin", body: form ? body : body === undefined ? undefined : JSON.stringify(body),
      headers: { "X-Requested-With": "wifi-manager", ...(body !== undefined && !form ? { "Content-Type": "application/json" } : {}) },
    });
  } catch {
    throw new ApiError(0, "The server cannot be reached. Check your connection and try again.");
  }
  if (r.ok) return r;
  const d = await r.json().then((x) => x.detail, () => null);
  if (r.status === 401 && !path.endsWith("/login") && !path.includes("/auth/")) onSignedOut();
  if (d && typeof d === "object") throw new ApiError(r.status, Object.values(d as Errors)[0] ?? "Check the form", d as Errors);
  throw new ApiError(r.status, typeof d === "string" ? d : "Something went wrong on the server. Try again.");
}

const json = async <T>(m: string, p: string, b?: unknown): Promise<T> => (await call(m, p, b)).json();
export const get = <T>(p: string) => json<T>("GET", p);
export const post = <T = unknown>(p: string, b: unknown = {}) => json<T>("POST", p, b);
export const put = <T = unknown>(p: string, b: unknown) => json<T>("PUT", p, b);
export const patch = <T = unknown>(p: string, b: unknown) => json<T>("PATCH", p, b);
export const del = <T = unknown>(p: string) => json<T>("DELETE", p);

export async function download(path: string): Promise<void> {
  const r = await call("GET", path);
  const name = /filename=([\w.-]+)/.exec(r.headers.get("Content-Disposition") ?? "")?.[1] ?? "download";
  const url = URL.createObjectURL(await r.blob());
  const a = Object.assign(document.createElement("a"), { href: url, download: name });
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
}

export interface Device { id: number; mac: string; label: string; blocked: boolean; private_mac: boolean; last_seen_at: string | null }
export interface User {
  id: number; username: string; full_name: string; team: string; department: string; description: string;
  status: "active" | "blocked" | "expired"; plan_id: number | null; plan: string; quota_mb: number; quota_period: string;
  quota_action: string; device_limit: number; starts_on: string | null; expires_on: string | null; used_today: number;
  online: boolean; devices: Device[]; warning?: string;
}
export interface UserDetail extends User {
  history: { day: string; bytes: number }[]; quota_used: number; blocked_sites: string[];
  logins: { at: string; ok: boolean; reason: string; mac: string }[];
}
export interface Plan { id: number; name: string; down_kbps: number; up_kbps: number; aruba_role: string; users: number }
export interface Session {
  id: number; user_id: number; username: string; full_name: string; guest: boolean; mac: string; ip: string; ap: string;
  started_at: string; updated_at: string; stale: boolean; used_today: number; app: { site: string; name: string; minutes: number } | null;
}
export interface Site { site: string; name: string; blocked: boolean; bytes: number; minutes: number; last_seen_at: string | null; active_now: boolean }
export interface SiteReport { sizes: boolean; id: number; full_name: string; collecting: boolean; total_bytes: number; other_bytes: number; minutes: number; used: Site[]; not_used: Site[] }
export interface Voucher {
  id: number; username: string; password: string | null; status: string; valid_minutes: number; guest_name: string;
  sponsor: string; expires_at: string | null; macs: string[]; device_limit: number;
}
export interface Me { kind: "staff" | "user"; name: string; username: string; role: string; step?: "" | "enrol" | "code" | "password"; permissions: string[] }
