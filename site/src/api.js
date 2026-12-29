// The ONLY file that talks to the API. The website reads public data (no login, no secrets):
//   GET /chat/settings   phone number, whether orders and bookings are on
//   GET /chat/branches   branches, addresses, hours, open now?
//   GET /chat/menu       the menu (with ?branch=: that branch's prices and live stock)
//   GET /chat/deals      the deals on offer
//   GET /chat/delivery/areas   delivery areas, fee, minimum order, minutes
// ... and does two things itself (app/routers/site.py):
//   GET /site/tables + POST /site/bookings   the "Book a table" form
//   POST /site/track                         "Track order": order number + phone number
// Ordering happens in the customer app (the chat bubble), never here.
import { useEffect, useState } from "react";
import { API_URL } from "./config.js";

const CACHE_MINUTES = 5;   // moving between pages doesn't ask the API again for 5 minutes

async function getJson(path) {
  const key = `ut_site:${path}`;
  try {
    const saved = JSON.parse(sessionStorage.getItem(key) || "null");
    if (saved && Date.now() - saved.at < CACHE_MINUTES * 60000) return saved.data;
  } catch { /* private mode: no cache, that's fine */ }

  // A free Render server sleeps when nobody uses it; the first request wakes it (up to about a minute).
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 90000);
  try {
    const res = await fetch(API_URL + path, { signal: controller.signal });
    if (!res.ok) throw new Error(`The server answered ${res.status}`);
    const data = await res.json();
    try { sessionStorage.setItem(key, JSON.stringify({ at: Date.now(), data })); } catch { /* full or blocked */ }
    return data;
  } finally {
    clearTimeout(timer);
  }
}

// A request that must be fresh (free tables, a booking, an order's status): never cached. A problem the visitor can fix
// ("that time has passed") arrives as the API's own sentence in error.message.
async function ask(method, path, body) {
  let res;
  try {
    res = await fetch(API_URL + path, { method, headers: body ? { "Content-Type": "application/json" } : undefined,
      body: body ? JSON.stringify(body) : undefined });
  } catch {
    throw new Error("We couldn't reach the restaurant's server. Please check your internet and try again.");
  }
  const data = await res.json().catch(() => null);
  if (!res.ok) {
    const error = new Error(typeof data?.detail === "string" ? data.detail : "Something is not right. Please check the form and try again.");
    error.status = res.status;
    throw error;
  }
  return data;
}

export const api = {
  tables: (branch, date, guests) => ask("GET", `/site/tables?${new URLSearchParams({ branch, date, guests })}`),
  tableMap: (branch, date, time, guests) => ask("GET", `/site/table-map?${new URLSearchParams({ branch, date, time, guests })}`),
  book: (booking) => ask("POST", "/site/bookings", booking),
  track: (order_no, phone) => ask("POST", "/site/track", { order_no, phone }),
  settings: () => getJson("/chat/settings"),
  branches: () => getJson("/chat/branches"),
  menu: (branch) => getJson(`/chat/menu${branch ? `?branch=${encodeURIComponent(branch)}` : ""}`),
  deals: () => getJson("/chat/deals"),
  areas: () => getJson("/chat/delivery/areas"),
};

// Pictures come from the API as "/chat/images/MENU001": add the API's address in front.
export const imageUrl = (path) => (path ? API_URL + path : null);

// useData(() => api.menu()) gives { data, error, slow, retry } to a page.
//   slow = true after 4 seconds: the server is probably waking up, so the page says so.
export function useData(load, deps = []) {
  const [state, setState] = useState({ data: null, error: null, slow: false });
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let alive = true;
    setState((old) => ({ ...old, error: null, slow: false }));
    const slowTimer = setTimeout(() => alive && setState((old) => ({ ...old, slow: true })), 4000);
    load()
      .then((data) => alive && setState({ data, error: null, slow: false }))
      .catch((error) => alive && setState({ data: null, error, slow: false }))
      .finally(() => clearTimeout(slowTimer));
    return () => { alive = false; clearTimeout(slowTimer); };
  }, [attempt, ...deps]); // eslint-disable-line react-hooks/exhaustive-deps
  return { ...state, retry: () => setAttempt((n) => n + 1) };
}
