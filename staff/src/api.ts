// Everything that talks to the API (FastAPI). The address comes from VITE_API_URL (see .env.example).
export const API: string = (import.meta.env.VITE_API_URL || "http://localhost:8000").replace(/\/+$/, "");
export type Row = Record<string, any>;          // one record from the API; the fields are listed in app/dashboard/screens.py

const KEY = "ut_staff_token";
let memoryToken: string | null = null;          // used when the browser does not allow storage

export function token(): string | null {
  try { return localStorage.getItem(KEY) ?? memoryToken; } catch { return memoryToken; }
}
export function setToken(value: string | null) {
  memoryToken = value;
  try { value ? localStorage.setItem(KEY, value) : localStorage.removeItem(KEY); } catch { /* private window */ }
}

export class ApiError extends Error {
  constructor(message: string, public status: number) { super(message); }
}

let onSignedOut: () => void = () => {};
export function whenSignedOut(f: () => void) { onSignedOut = f; }

export async function call<T = Row>(path: string, body?: unknown): Promise<T> {
  const headers: Record<string, string> = {};
  const t = token();
  if (t) headers.Authorization = `Bearer ${t}`;
  if (body !== undefined) headers["Content-Type"] = "application/json";
  let r: Response;
  try {
    r = await fetch(API + path, { method: body === undefined ? "GET" : "POST", headers, body: body === undefined ? undefined : JSON.stringify(body) });
  } catch {
    throw new ApiError("No connection to the server. Check the internet; it is tried again by itself.", 0);
  }
  const data = await r.json().catch(() => null);
  if (r.ok) return data as T;
  if (r.status === 401 && t) { setToken(null); onSignedOut(); }
  const text = typeof data?.detail === "string" ? data.detail : r.status >= 500 ? "The server has a problem. Try again in a moment." : "That did not work. Check the form.";
  throw new ApiError(text, r.status);
}

export function query(params: Row): string {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== null && v !== "") p.set(k, String(v));
  const s = p.toString();
  return s ? `?${s}` : "";
}
