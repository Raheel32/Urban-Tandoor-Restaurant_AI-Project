// The app's MEMORY while it is open: the chat, the cart, who is logged in, which screen is showing.
// Every screen reads it with useApp() and changes it ONLY through the actions below.
// (React "context": one shared object that any component can read, instead of passing it down by hand.)
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import { api, ApiError, store } from "./api.js";

const AppContext = createContext(null);
export const useApp = () => useContext(AppContext);

// ---------------------------------------------------------------- screens = the part of the address after "#"
// #/add/MENU001/UTG-KHI-001 = the website's "+ Add to order" (App.jsx AddFromSite)
// #/  #/menu  #/menu/BBQ  #/checkout  #/order/ORD-2026-000001  #/login  #/account
// Using the address means the phone's BACK button works and a screen can be shared or reloaded.
function readRoute() {
  const parts = decodeURIComponent(window.location.hash.replace(/^#\/?/, "")).split("/").filter(Boolean);
  return { name: parts[0] || "home", param: parts[1] || null, extra: parts[2] || null };
}

export const embedded = new URLSearchParams(window.location.search).has("embed");   // inside the website widget

// The website around the widget may open the chat at a screen with words ready in the message box ("Book a table"
// button). The words only FILL the box: the customer still presses send. Screens are limited to the app's own.
const SCREENS = new Set(["home", "menu", "checkout", "order", "login", "account", "add", "book", "hub", "card", "suggest"]);
const DRAFT_MAX = 200;
const cleanDraft = (text) => (typeof text === "string" ? text.replace(/[\u0000-\u001f]/g, " ").trim().slice(0, DRAFT_MAX) : "");
const safePath = (path) => {
  if (typeof path !== "string" || !/^\/[\w\-/%.]*$/.test(path)) return null;
  return SCREENS.has(path.split("/").filter(Boolean)[0] || "home") ? path : null;
};

export function AppProvider({ children }) {
  const [route, setRoute] = useState(readRoute);
  const [s, setS] = useState({
    ready: false, fatal: null,
    settings: null, branches: [], areas: { enabled: false, areas: [] },
    sid: null, cart: { branch: null, lines: [], items_count: 0, subtotal_pkr: 0 }, orders: [], account: null,
    messagesLeft: null, reviewWaiting: false,
    messages: [], suggestions: { quick_replies: [], upsell: null },
    chatExpired: false,                                  // the saved chat was gone when the app started (Home says so)
    table: null,                                         // the table whose QR code was scanned (docs/QR_TABLES.md)
    live: null, liveChat: false,                         // talk to staff (docs/LIVE_CHAT.md)
    sending: false, busy: false,
    menus: {}, me: null, toast: null, cartOpen: false,
    draft: embedded && cleanDraft(new URLSearchParams(window.location.search).get("prefill"))
      ? { text: cleanDraft(new URLSearchParams(window.location.search).get("prefill")), at: Date.now() } : null,
  });
  const ref = useRef(s);           // the latest state, for actions that run after an await
  ref.current = s;
  const patch = useCallback((changes) => setS((old) => ({ ...old, ...(typeof changes === "function" ? changes(old) : changes) })), []);

  useEffect(() => {
    const onHash = () => { setRoute(readRoute()); window.scrollTo(0, 0); };
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);
  const go = useCallback((path) => { window.location.hash = path; }, []);
  // Like go(), but the screen we leave is not kept: "back" must never show the login page to somebody who is logged in.
  const swap = useCallback((path) => { window.location.replace(`#${path}`); }, []);

  // Messages from the website around the widget (widget.js): open a screen, put words in the message box.
  useEffect(() => {
    if (!embedded) return undefined;
    const onMessage = (event) => {
      if (event.source !== window.parent || !event.data || event.data.type !== "urban-tandoor:open") return;
      const path = safePath(event.data.path);
      if (path) window.location.hash = path;
      const text = cleanDraft(event.data.prefill);
      if (text) patch({ draft: { text, at: Date.now() } });
    };
    window.addEventListener("message", onMessage);
    return () => window.removeEventListener("message", onMessage);
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const toast = useCallback((text, kind = "info") => {
    patch({ toast: { text, kind, at: Date.now() } });
  }, [patch]);
  useEffect(() => {
    if (!s.toast) return undefined;
    const timer = setTimeout(() => patch({ toast: null }), s.toast.kind === "info" ? 2400 : 4500);
    return () => clearTimeout(timer);
  }, [s.toast, patch]);

  // Most API answers carry the whole picture (cart, orders, account ...): copy it into memory.
  const applyView = useCallback((data, { quiet = false } = {}) => {
    if (!data) return;
    patch((old) => ({
      sid: data.sid || old.sid,
      cart: data.cart || old.cart,
      orders: data.orders || old.orders,
      account: data.account !== undefined ? data.account : old.account,
      messagesLeft: data.messages_left ?? old.messagesLeft,
      reviewWaiting: data.review_waiting ?? old.reviewWaiting,
      suggestions: data.suggestions || old.suggestions,
      live: data.live !== undefined ? data.live : old.live,
      table: data.table !== undefined ? data.table : old.table,
      liveChat: data.live_chat ?? old.liveChat,
      messages: data.messages || old.messages,
    }));
    if (data.sid) store.set("ut_sid", data.sid);
    if (!quiet) (data.notices || []).forEach((n) => toast(n, "warn"));
  }, [patch, toast]);

  // ---------------------------------------------------------------- starting up
  const loadMe = useCallback(async () => {
    if (!store.get("ut_token")) { patch({ me: null }); return null; }
    try {
      const me = await api.me();
      patch({ me });
      return me;
    } catch (e) {
      if (e.status === 401) store.set("ut_token", null);
      patch({ me: null });
      return null;
    }
  }, [patch]);

  const startChat = useCallback(async (sid) => {
    let data;
    try {
      data = await api.startChat(sid);
    } catch (e) {
      if (e.status !== 401) throw e;
      store.set("ut_token", null);             // the login expired: carry on as a guest
      data = await api.startChat(sid);
    }
    const expired = !!sid && data.resumed === false;    // a new chat instead of the saved one: a line on Home, not a message over it
    applyView(data, { quiet: expired });
    patch({ messages: data.messages || [], chatExpired: expired });
    return data;
  }, [applyView, patch]);

  const init = useCallback(async () => {
    patch({ fatal: null });
    try {
      const [settings, branches, areas] = await Promise.all([
        api.settings(), api.branches(), api.deliveryAreas().catch(() => ({ enabled: false, areas: [] }))]);
      patch({ settings, branches, areas });
      await startChat(store.get("ut_sid"));
      await loadMe();
      patch({ ready: true });
    } catch (e) {
      patch({ fatal: e.message || "The app could not start." });
    }
  }, [patch, startChat, loadMe]);
  const started = useRef(false);                 // React's development mode runs effects twice: start only once
  useEffect(() => {
    if (started.current) return;
    started.current = true;
    init();
  }, [init]);

  // A chat that expired (24 hours after its last message) is simply replaced by a new one.
  const recover = useCallback(async (e) => {
    if (e instanceof ApiError && e.status === 404 && /chat was not found/i.test(e.message)) {
      await startChat(null);
      toast("Purani chat khatam ho gayi thi, nayi chat shuru ho gayi hai.", "warn");
      return true;
    }
    return false;
  }, [startChat, toast]);

  // ---------------------------------------------------------------- the chat
  const send = useCallback(async (text) => {
    const clean = (text || "").trim();
    if (!clean || ref.current.sending) return;
    patch((old) => ({ sending: true, messages: [...old.messages, { role: "user", text: clean }],
                      suggestions: { quick_replies: [], upsell: null } }));
    try {
      const data = await api.send(ref.current.sid, clean);
      if (!data.messages) patch((old) => ({ messages: [...old.messages, { role: "assistant", ...data.reply }] }));
      applyView(data);                                // with staff: the server sends every message (data.messages)
    } catch (e) {
      if (await recover(e)) return;
      const state = e.status === 429 ? "limit" : e.status === 0 ? "offline" : "error";
      patch((old) => ({ messages: [...old.messages, { role: "assistant", text: e.message, state }] }));
    } finally {
      patch({ sending: false });
    }
  }, [patch, applyView, recover]);

  // ---------------------------------------------------------------- talk to staff (polls while a person answers)
  const talkToStaff = useCallback(async (reason) => {
    if (ref.current.busy) return;
    patch({ busy: true });
    try {
      applyView(await api.talkToStaff(ref.current.sid, reason));
    } catch (e) {
      if (!(await recover(e))) toast(e.message, "error");
    } finally {
      patch({ busy: false });
    }
  }, [patch, applyView, recover, toast]);
  const liveOn = s.live && (s.live.state === "waiting" || s.live.state === "staff");
  useEffect(() => {
    if (!liveOn || !s.sid) return undefined;
    const timer = setInterval(async () => {
      try {
        const data = await api.live(ref.current.sid);
        patch({ live: data.live, messages: data.messages });
      } catch { /* the next tick tries again */ }
    }, 4000);
    return () => clearInterval(timer);
  }, [liveOn, s.sid, patch]);

  // ---------------------------------------------------------------- cart buttons (no AI)
  const cartStep = useCallback(async (call, { quiet = false } = {}) => {
    if (ref.current.busy) return null;
    patch({ busy: true });
    try {
      const before = ref.current.suggestions;
      const data = await call(ref.current.sid);
      const offer = before.upsell;
      if (offer && !data.suggestions?.upsell && !data.cart?.lines.some((l) => l.menu_id === offer.menu_id)) {
        data.suggestions = { ...before, deal_hint: data.suggestions?.deal_hint || null };   // keep the unanswered upsell
      }
      applyView(data);
      if (data.message && !(quiet === true || (typeof quiet === "function" && quiet(data.message)))) toast(data.message);
      return data;
    } catch (e) {
      if (!(await recover(e))) toast(e.message, "error");
      return null;
    } finally {
      patch({ busy: false });
    }
  }, [patch, applyView, toast, recover]);

  // move = true: the cart has dishes and the customer agreed to move them to this branch (e.g. it delivers to their area)
  const setBranch = useCallback((branch, move = false) => cartStep((sid) => api.setBranch(sid, branch, move),
                                                        { quiet: (m) => /^Branch set to [^.]*\.$/.test(m) }), [cartStep]);   // the header shows the branch
  // A plain "Added 1 × ..." needs no message (the - n + shows it); a warning about stock or size does.
  const add = useCallback((menuId, qty = 1) => cartStep((sid) => api.add(sid, menuId, qty),
                                                        { quiet: (m) => /^Added [^.]*\.$/.test(m) }), [cartStep]);
  // From the website: the dish goes in the cart. A cart that has no branch yet gets the branch chosen on the website.
  const addFromSite = useCallback((menuId, branch) => cartStep(async (sid) => {
    if (!ref.current.cart.branch && branch) await api.setBranch(sid, branch);
    return api.add(sid, menuId, 1);
  }), [cartStep]);
  const addDeal = useCallback((dealId, choices) => cartStep((sid) => api.addDeal(sid, dealId, choices)), [cartStep]);
  const switchDeal = useCallback((dealId) => cartStep((sid) => api.switchDeal(sid, dealId)), [cartStep]);
  const setQty = useCallback((lineId, qty) => cartStep((sid) => api.setQty(sid, lineId, qty), { quiet: true }), [cartStep]);
  const clearCart = useCallback(() => cartStep((sid) => api.clearCart(sid)), [cartStep]);
  const reorder = useCallback(async (orderNo) => {
    const data = await cartStep((sid) => api.reorder(sid, orderNo));
    if (data) patch({ cartOpen: true });
  }, [cartStep, patch]);

  // How many of a dish are in the cart, and the - / + of the menu cards.
  const qtyOf = useCallback((menuId) => s.cart.lines.filter((l) => l.menu_id === menuId).reduce((n, l) => n + l.qty, 0), [s.cart]);
  const less = useCallback((menuId) => {
    const line = [...ref.current.cart.lines].reverse().find((l) => l.menu_id === menuId);
    if (line) setQty(line.line_id, line.qty - 1);
  }, [setQty]);

  const menuFor = useCallback(async (branchId) => {
    const key = branchId || "all";
    if (ref.current.menus[key]) return ref.current.menus[key];
    const menu = await api.menu(branchId);
    patch((old) => ({ menus: { ...old.menus, [key]: menu } }));
    return menu;
  }, [patch]);
  const refreshMenu = useCallback((branchId) => {      // stock changes: fetch again after an order
    patch((old) => { const menus = { ...old.menus }; delete menus[branchId || "all"]; return { menus }; });
  }, [patch]);

  // "Points: Rs 200 off" under an order summary in the chat: the same order again with the new total (docs/LOYALTY.md)
  const usePoints = useCallback(async (use, label) => {
    const data = await cartStep((sid) => api.usePoints(sid, use));
    if (data) patch((old) => ({ messages: [...old.messages, { role: "user", text: label },
      { role: "assistant", text: use ? "Points lag gaye. Naya total dekh lein:" : "Theek hai, points nahi lagaye. Total:", card: data.card }] }));
  }, [cartStep, patch]);

  // What a quick-reply button does when it is tapped (see docs/APP_API.md, section 3).
  const quick = useCallback((q) => {
    if (q.action === "send") send(q.value);
    else if (q.action === "add") add(q.value);
    else if (q.action === "branch") setBranch(q.value);
    else if (q.action === "menu") go("/menu");
    else if (q.action === "checkout") go("/checkout");
    else if (q.action === "points") usePoints(q.value === "yes", q.label);
    else if (q.action === "track") go(`/order/${q.value}`);
    else if (q.action === "dismiss") patch((old) => ({ suggestions: { ...old.suggestions, upsell: null, quick_replies: [] } }));
  }, [send, add, setBranch, usePoints, go, patch]);

  // ---------------------------------------------------------------- logging in and out
  const afterLogin = useCallback(async (result) => {
    store.set("ut_token", result.token);
    store.set("ut_ref", null);                    // a friend's code counts for one new account
    await loadMe();
    await startChat(ref.current.sid);             // the chat now knows who is logged in
  }, [loadMe, startChat]);
  const login = useCallback(async (phone, pin, remember) => afterLogin(await api.login(phone, pin, remember)), [afterLogin]);
  const register = useCallback(async (phone, name, pin, remember, marketing) =>
    afterLogin(await api.register(phone, name, pin, remember, marketing)), [afterLogin]);
  const logout = useCallback(async () => {
    try { await api.logout(); } catch { /* already gone */ }
    store.set("ut_token", null);
    patch({ me: null });
    await startChat(ref.current.sid);
  }, [patch, startChat]);
  const forgetMe = useCallback(async (pin) => {
    await api.forget(pin);
    store.set("ut_token", null);
    patch({ me: null });
    await startChat(ref.current.sid);
  }, [patch, startChat]);
  const newChat = useCallback(async () => {
    const old = ref.current.sid;
    await startChat(null);
    if (old) api.deleteChat(old).catch(() => {});
  }, [startChat]);

  const value = useMemo(() => ({
    // app.toast("...") shows a message; app.toastMessage is the one showing now.
    ...s, toastMessage: s.toast, route, go, swap, patch, toast, applyView, init, startChat, loadMe, recover,
    send, talkToStaff, setBranch, add, addFromSite, addDeal, switchDeal, setQty, less, qtyOf, clearCart, reorder, menuFor, refreshMenu, quick,
    login, register, logout, forgetMe, newChat,
  }), [s, route, go, swap, patch, toast, applyView, init, startChat, loadMe, recover, send, talkToStaff, setBranch, add, addFromSite, addDeal, switchDeal,
      setQty, less, qtyOf,
       clearCart, reorder, menuFor, refreshMenu, quick, login, register, logout, forgetMe, newChat]);
  return <AppContext.Provider value={value}>{children}</AppContext.Provider>;
}
