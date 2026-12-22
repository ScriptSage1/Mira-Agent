// Thin fetch wrapper. Session is an HttpOnly cookie; mutating requests carry the CSRF header the API requires.
// Teachers and students have separate cookies, so each tab remembers which of the two it is using.

const TAB_ROLE_KEY = "mira.tabRole";

/** The session this tab uses. A new tab has none yet, so a deep link decides; elsewhere the server picks. */
function tabRole(): string | null {
  const saved = sessionStorage.getItem(TAB_ROLE_KEY);
  if (saved) return saved;
  if (/^\/results(\/|$)/.test(location.pathname)) return "student";
  if (/^\/(exams|review)\//.test(location.pathname)) return "teacher";
  return null;
}

export function setTabRole(role: string) {
  sessionStorage.setItem(TAB_ROLE_KEY, role);
}

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

function detailMessage(body: unknown, fallback: string): string {
  if (body && typeof body === "object" && "detail" in body) {
    const d = (body as { detail: unknown }).detail;
    if (typeof d === "string") return d;
    if (Array.isArray(d))
      return d
        .map((e) => (e && typeof e === "object" && "msg" in e ? String((e as { msg: unknown }).msg) : String(e)))
        .join("; ");
  }
  return fallback;
}

export async function api<T = unknown>(method: string, path: string, body?: unknown): Promise<T> {
  const init: RequestInit = { method, credentials: "same-origin", headers: {} as Record<string, string> };
  const headers = init.headers as Record<string, string>;
  if (method !== "GET") headers["X-Requested-With"] = "MiraAgent";
  const role = tabRole();
  if (role) headers["X-Session-Role"] = role;
  if (body instanceof FormData) init.body = body;
  else if (body !== undefined) {
    headers["Content-Type"] = "application/json";
    init.body = JSON.stringify(body);
  }
  const res = await fetch(`/api${path}`, init);
  const text = await res.text();
  let data: unknown = undefined;
  try {
    data = text ? JSON.parse(text) : undefined;
  } catch {
    data = text;
  }
  if (!res.ok) throw new ApiError(res.status, detailMessage(data, `${res.status} ${res.statusText}`));
  return data as T;
}

export const get = <T,>(p: string) => api<T>("GET", p);
export const post = <T,>(p: string, b?: unknown) => api<T>("POST", p, b ?? {});
export const put = <T,>(p: string, b?: unknown) => api<T>("PUT", p, b ?? {});
export const patch = <T,>(p: string, b?: unknown) => api<T>("PATCH", p, b ?? {});
export const del = <T,>(p: string) => api<T>("DELETE", p);

export function errorText(e: unknown): string {
  return e instanceof Error ? e.message : String(e);
}
