// Access token lives in memory only. The refresh token is an httpOnly cookie the browser sends itself.
let accessToken: string | null = null;
let refreshing: Promise<boolean> | null = null;

export const setToken = (t: string | null) => { accessToken = t; };
export class ApiError extends Error {
  constructor(public status: number, message: string) { super(message); }
}

function messageFrom(body: any, fallback: string): string {
  if (!body) return fallback;
  if (typeof body.detail === "string") return body.detail;
  if (Array.isArray(body.detail) && body.detail[0]?.msg) {
    const loc = body.detail[0].loc?.slice(-1)[0];
    return `${loc ? loc + ": " : ""}${String(body.detail[0].msg).replace(/^Value error, /, "")}`;
  }
  return fallback;
}

export async function refreshSession(): Promise<boolean> {
  refreshing ??= fetch("/api/v1/auth/refresh", { method: "POST", credentials: "same-origin", headers: { "X-LeadPilot-Client": "web" } })
    .then(async (r) => {
      if (!r.ok) { setToken(null); return false; }
      setToken((await r.json()).access_token);
      return true;
    })
    .catch(() => false)
    .finally(() => { refreshing = null; });
  return refreshing;
}

export async function api<T = any>(path: string, init: RequestInit & { json?: unknown } = {}, retry = true): Promise<T> {
  const headers = new Headers(init.headers);
  headers.set("X-LeadPilot-Client", "web");
  if (accessToken) headers.set("Authorization", `Bearer ${accessToken}`);
  let body = init.body;
  if (init.json !== undefined) { headers.set("Content-Type", "application/json"); body = JSON.stringify(init.json); }
  const res = await fetch(`/api/v1${path}`, { ...init, headers, body, credentials: "same-origin" });
  if (res.status === 401 && retry && !path.startsWith("/auth/")) {
    if (await refreshSession()) return api<T>(path, init, false);
  }
  if (res.status === 204) return undefined as T;
  const data = await res.json().catch(() => null);
  if (!res.ok) throw new ApiError(res.status, messageFrom(data, "Something went wrong. Try again."));
  return data as T;
}

export const qs = (params: Record<string, string | number | boolean | undefined | null>) => {
  const u = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== null && v !== "") u.set(k, String(v));
  const s = u.toString();
  return s ? `?${s}` : "";
};

export async function download(path: string, filename: string) {
  const headers = new Headers({ "X-LeadPilot-Client": "web" });
  if (accessToken) headers.set("Authorization", `Bearer ${accessToken}`);
  const res = await fetch(`/api/v1${path}`, { headers, credentials: "same-origin" });
  if (!res.ok) throw new ApiError(res.status, "Export failed or you do not have permission.");
  const url = URL.createObjectURL(await res.blob());
  const a = document.createElement("a");
  a.href = url; a.download = filename; a.click();
  URL.revokeObjectURL(url);
}
