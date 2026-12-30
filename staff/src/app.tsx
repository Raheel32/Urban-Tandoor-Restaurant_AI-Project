// The frame around every screen: login, the menu, the top bar, sounds and messages.
import { createContext, lazy, Suspense, useContext, useCallback, useEffect, useMemo, useRef, useState, type ComponentType } from "react";
import { call, setToken, token, whenSignedOut, type Row } from "./api";
import { remember, ring, unlockSound } from "./device";
import { clock, day, howLong } from "./format";
import { Icon, type IconName } from "./icons";
import { findItem, MOVED, NAV, type Group } from "./nav";
import { HeadSlot, Messages, Shared, useMay, useShared, type Me, type Message } from "./state";
import { Button, Dialog, Empty, Note, Num, Pill, Text, useForm } from "./ui";

const PULSE_SECONDS = 8;
const from = (load: () => Promise<Record<string, unknown>>, name: string) =>
  lazy(async () => ({ default: (await load())[name] as ComponentType<{ part: string }> }));
const FindOrder = lazy(async () => ({ default: (await import("./screens/search")).FindOrder }));
const orders = () => import("./screens/orders"), floor = () => import("./screens/floor"), money = () => import("./screens/money");
const customers = () => import("./screens/customers"), stock = () => import("./screens/stock"), reports = () => import("./screens/reports");
const settings = () => import("./screens/settings"), admin = () => import("./screens/admin"), home = () => import("./screens/home"), books = () => import("./screens/books");
const SCREEN: Record<string, ComponentType<{ part: string }>> = {
  "new-order": from(() => import("./screens/neworder"), "NewOrder"), "payment-qr": from(settings, "PaymentQr"),
  expenses: from(books, "Expenses"), salaries: from(books, "Salaries"), profit: from(books, "Profit"), promos: from(books, "Promos"), tax: from(books, "Tax"),
  stand: from(() => import("./screens/stand"), "Stand"), suggestions: from(customers, "Suggestions"),
  suppliers: from(() => import("./screens/suppliers"), "Suppliers"), schedule: from(() => import("./screens/schedule"), "Schedule"),
  "gift-cards": from(() => import("./screens/giftcards"), "GiftCards"), "monthly-report": from(() => import("./screens/ownerreport"), "OwnerReport"),
  banners: from(() => import("./screens/banners"), "Banners"), charges: from(settings, "Charges"), rooms: from(settings, "Rooms"), attendance: from(() => import("./screens/attendance"), "Attendance"),
  home: from(home, "Home"), board: from(orders, "Board"), "kitchen-display": from(orders, "KitchenDisplay"),
  riders: from(orders, "Riders"), today: from(orders, "Today"), floor: from(floor, "Floor"),
  reservations: from(floor, "Reservations"), bills: from(money, "Bills"), day: from(money, "DayClose"), chats: from(customers, "LiveChats"),
  complaints: from(customers, "Complaints"), "chat-history": from(customers, "ChatHistory"), customers: from(customers, "Customers"),
  loyalty: from(customers, "Loyalty"), ratings: from(customers, "Ratings"), leads: from(customers, "Leads"), stock: from(stock, "Stock"),
  purchasing: from(stock, "Purchasing"), "stock-count": from(stock, "StockCount"), reports: from(reports, "Reports"),
  pairings: from(reports, "Pairings"), ask: from(reports, "AskAI"), menu: from(settings, "Menu"), deals: from(settings, "Deals"),
  hours: from(settings, "Hours"), areas: from(settings, "Areas"), printing: from(settings, "Printing"), staff: from(admin, "Staff"),
  activity: from(admin, "Activity"), branches: from(admin, "Branches"),
};

/** The address after the #:  #/bills/BILL-2026-000001?x=1  ->  path "bills", part "BILL-2026-000001" */
function usePath() {
  const read = () => { const [path, part = ""] = window.location.hash.replace(/^#\/?/, "").split("?")[0].split("/"); return { path: MOVED[path] ?? (path || "home"), part: decodeURIComponent(part) }; };
  const [at, set] = useState(read);
  useEffect(() => { const f = () => set(read()); window.addEventListener("hashchange", f); return () => window.removeEventListener("hashchange", f); }, []);
  return at;
}

export function App() {
  const [me, setMe] = useState<Me | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [checking, setChecking] = useState(!!token());
  const [notice, setNotice] = useState<string | null>(null);
  const load = useCallback(async () => {
    setChecking(true); setProblem(null);
    try { setMe(await call<Me>("/dash")); setNotice(null); } catch (e) { if (token()) setProblem((e as Error).message); }
    setChecking(false);
  }, []);
  useEffect(() => {
    whenSignedOut(() => { setMe(null); setNotice("Your login has ended. Log in again."); });
    if (token()) void load();
  }, [load]);
  useEffect(() => { window.addEventListener("pointerdown", unlockSound); return () => window.removeEventListener("pointerdown", unlockSound); }, []);
  const out = useCallback(async (reason?: string) => {
    try { await call("/auth/logout", {}); } catch { /* the token ends by itself */ }
    setToken(null); setMe(null); setNotice(reason ?? null);
  }, []);
  if (checking && !me) return <div className="login"><p className="muted" role="status">Opening…</p></div>;
  if (problem) return <div className="login"><Empty title="The dashboard could not open" icon="warn">{problem}<br /><Button onClick={load}>Try again</Button></Empty></div>;
  if (!me) return <Login notice={notice} done={load} />;
  return <Frame key={me.user.username ?? "open"} me={me} out={out} />;
}

function Login({ notice, done }: { notice: string | null; done: () => void }) {
  const [f, set] = useForm({ username: "", pin: "" });
  const [error, setError] = useState<string | null>(null), [busy, setBusy] = useState(false);
  const send = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!f.username.trim() || !f.pin) return setError("Enter your username and PIN.");
    setBusy(true); setError(null);
    try { const r = await call("/auth/login", { username: f.username.trim(), pin: f.pin }); setToken(r.token); remember("active", String(Date.now())); done(); }
    catch (x) { setError((x as Error).message); set("pin")(""); }
    setBusy(false);
  };
  return (
    <main className="login">
      <form className="card" onSubmit={send}>
        <div className="brand"><span><Icon name="fire" size={24} /></span><div><b>Urban Tandoor · Staff</b><small>Log in to start your shift</small></div></div>
        {notice && !error && <Note tone="warn">{notice}</Note>}
        {error && <div role="alert"><Note tone="bad">{error}</Note></div>}
        <Text label="Username" value={f.username} onChange={set("username")} autoFocus maxLength={30} autoCapitalize="none" autoComplete="username" />
        <Text label="PIN" type="password" value={f.pin} onChange={set("pin")} autoComplete="current-password" />
        <Button type="submit" kind="main" wide busy={busy}>{busy ? "Logging in…" : "Log in"}</Button>
        <p className="muted small">Forgot your PIN, or locked out? A manager can set a new one under Staff & PINs.</p>
      </form>
    </main>
  );
}

interface Alert { id: number; text: string; kind: string; at: string }
const ALERT_SCREEN: Record<string, string> = { order: "board", waiting: "board", kitchen: "board", cancelled: "board", booking: "reservations", chat: "chats", complaint: "complaints", table: "floor" };
const plain = (t: string) => t.replace(/^[^\p{L}\p{N}#]+/u, "");          // the API's texts start with an emoji for the old app

function Frame({ me, out }: { me: Me; out: (reason?: string) => void }) {
  const { path, part } = usePath();
  const [branchId, setBranchId] = useState(() => { const b = remember("branch"); return me.branches.some((x) => x.id === b) ? b! : me.branches[0]?.id; });
  const branch = me.branches.find((b) => b.id === branchId) ?? me.branches[0];
  const [version, setVersion] = useState(0), bump = useCallback(() => setVersion((v) => v + 1), []);
  const [messages, setMessages] = useState<Message[]>([]), [alerts, setAlerts] = useState<Alert[]>([]);
  const [frame, setFrame] = useState<Row | null>(null), [offline, setOffline] = useState(false);
  const [soundOn, setSoundOn] = useState(() => (remember("sound") ?? (me.sound ? "1" : "0")) === "1");
  const [slot, setSlot] = useState<HTMLElement | null>(null);
  const counter = useRef(0), soundRef = useRef(soundOn), main = useRef<HTMLElement>(null);
  soundRef.current = soundOn;
  const say = useCallback((text: string, tone: Message["tone"] = "info") => {
    const id = ++counter.current;
    setMessages((m) => [...m.slice(-2), { id, tone, text }]);
    setTimeout(() => setMessages((m) => m.filter((x) => x.id !== id)), tone === "bad" ? 9000 : 5000);
  }, []);
  const go = useCallback((to: string) => { window.location.hash = `#/${to}`; }, []);
  useEffect(() => { window.scrollTo(0, 0); }, [path]);
  useEffect(() => { document.title = `${path === "home" ? "Home" : findItem(path)?.label ?? "Staff"} · Urban Tandoor`; }, [path]);

  // the pulse: top bar, small numbers, and what is new (sound)
  useEffect(() => {
    if (!branch) return;
    let memory: Row | null = null, stop = false, timer = 0;
    const beat = async () => {
      window.clearTimeout(timer);
      try {
        const r = await call(`/dash/${branch.id}/pulse`, { memory });
        if (stop) return;
        memory = r.memory; setFrame(r); setOffline(false);
        if (r.events.length) {
          const at = clock(r.now);
          setAlerts((a) => [...r.events.map((e: Row) => ({ id: ++counter.current, text: plain(e.text), kind: e.kind, at })), ...a].slice(0, 20));
          r.events.forEach((e: Row) => say(plain(e.text)));
          if (soundRef.current) ring(["order", "chat", "booking"].find((k) => r.events.some((e: Row) => e.sound === k)) ?? "booking");
          bump();
        }
      } catch (e) { if (!stop) setOffline(true); }
      if (!stop) timer = window.setTimeout(beat, PULSE_SECONDS * 1000);
    };
    setFrame(null); void beat();
    window.addEventListener("ut-pulse", beat);
    return () => { stop = true; window.clearTimeout(timer); window.removeEventListener("ut-pulse", beat); };
  }, [branch, bump, say]);
  useEffect(() => { if (version) window.dispatchEvent(new Event("ut-pulse")); }, [version]);

  // log out after a while without use (the kitchen tablet has its own, longer time)
  useEffect(() => {
    const limit = (path === "kitchen-display" ? me.tablet_idle_minutes : me.idle_minutes) * 60_000;
    const used = () => remember("active", String(Date.now()));
    const look = () => { if (limit && Date.now() - Number(remember("active") || Date.now()) > limit) out(`Logged out after ${limit / 60_000} minutes without use. Log in again.`); };
    look(); used();
    const t = setInterval(look, 20_000), kinds = ["pointerdown", "keydown"] as const;
    kinds.forEach((k) => window.addEventListener(k, used));
    return () => { clearInterval(t); kinds.forEach((k) => window.removeEventListener(k, used)); };
  }, [me, out, path]);

  const shared = useMemo(() => ({ me, branch, version, bump, say, go, frame }), [me, branch, version, bump, say, go, frame]);
  if (!branch) return <div className="login"><Empty title="No branch yet" icon="warn">Your account has no branch. Ask an admin.<br /><Button onClick={() => out()}>Log out</Button></Empty></div>;
  const change = (id: string) => { setBranchId(id); remember("branch", id); setAlerts([]); };
  const item = findItem(path), startFirst = !!frame?.start_day_first;
  const allowed = path === "home" || (!!item && item.may.some((p) => me.permissions.includes(p)));
  const Screen = SCREEN[path];
  const body = startFirst ? <StartDay /> : !Screen ? <Empty title="This page does not exist" icon="search"><Button onClick={() => go("home")}>Go to Home</Button></Empty>
    : !allowed ? <Empty title="Not for your role" icon="lock">Your role ({me.user.role_label}) cannot open this screen. Ask a manager if you need it.</Empty>
      : <Suspense fallback={<p className="muted" role="status">Opening…</p>}><Screen key={`${branch.id}/${path}`} part={part} /></Suspense>;
  const toasts = <div className="toasts" role="status">{messages.map((m) => <div key={m.id} className={`toast ${m.tone}`}>
    <Icon name={m.tone === "ok" ? "circle" : m.tone === "bad" ? "late" : "bell"} /><span>{m.text}</span>
    <button type="button" aria-label="Close message" onClick={() => setMessages((x) => x.filter((y) => y.id !== m.id))}><Icon name="close" size={18} /></button></div>)}</div>;
  const sound = { on: soundOn, set: (v: boolean) => { setSoundOn(v); remember("sound", v ? "1" : "0"); if (v) ring("order"); } };
  if (path === "kitchen-display" && allowed && !startFirst) return <Shared.Provider value={shared}><SoundContext.Provider value={sound}><Messages.Provider value={messages}>{body}{toasts}</Messages.Provider></SoundContext.Provider></Shared.Provider>;
  return (
    <Shared.Provider value={shared}><SoundContext.Provider value={sound}><Messages.Provider value={messages}>
      <a className="skip" href="#main" onClick={(e) => { e.preventDefault(); main.current?.focus(); }}>Skip the menu</a>
      <HeadSlot.Provider value={slot}><div className="shell">
        {!startFirst && <Side path={path} />}
        <div className="right">
          <TopBar change={change} alerts={alerts} out={out} />
          <main id="main" ref={main} tabIndex={-1}>
            {offline && <Note tone="bad">No connection to the server. It is tried again every few seconds; what you see may be old.</Note>}
            {!startFirst && frame?.day && frame.day.minutes > 1440 && ["home", "bills", "day", "today"].includes(path) &&
              <Note tone="warn">This day has been open for <b>{howLong(frame.day.minutes)}</b>. New payments are still counted on that old day. {me.permissions.includes("day.manage") ? "Count the cash and close it under Day close, then start a new day." : "Ask a manager to close it and start a new day."}</Note>}
            {!startFirst && allowed && Screen && path !== "home" && <Head path={path} slot={setSlot} />}
            {body}
          </main>
        </div>
        {!startFirst && <BottomBar path={path} />}
      </div></HeadSlot.Provider>
      {toasts}
    </Messages.Provider></SoundContext.Provider></Shared.Provider>
  );
}

const SoundContext = createContext<{ on: boolean; set: (v: boolean) => void }>({ on: false, set: () => {} });
export const useSound = () => useContext(SoundContext);

function useGroups() {
  const may = useMay();
  return NAV.map((g) => ({ ...g, items: g.items.filter((i) => may(...i.may)) })).filter((g) => tabsOf(g).length);
}

const tabsOf = (g: Group) => g.items.filter((i) => !i.hidden);
function useCount() {
  const { frame } = useShared();
  return (...keys: (string | undefined)[]) => keys.reduce((s, k) => s + ((k && (frame?.badges?.[k] as number)) || 0), 0);
}

/** One line per group. A line opens the first screen of its group; the others are the tabs of that page. */
function Groups({ path, onPick }: { path: string; onPick?: () => void }) {
  const { go } = useShared(), groups = useGroups(), count = useCount();
  const pick = (to: string) => { go(to); onPick?.(); };
  return (
    <>
      <button type="button" className="nav-top" aria-current={path === "home" ? "page" : undefined} onClick={() => pick("home")}><Icon name="home" /><span>Home</span></button>
      {groups.map((g) => {
        const n = count(...g.items.map((i) => i.badge));
        return <button key={g.label} type="button" className="nav-top" aria-current={g.items.some((i) => i.path === path) ? "page" : undefined} onClick={() => pick(tabsOf(g)[0].path)}>
          <Icon name={g.icon} /><span>{g.label}</span>{n > 0 && <b className="count" aria-label={`${n} waiting`}>{n}</b>}</button>;
      })}
    </>
  );
}

function Side({ path }: { path: string }) {
  return (
    <nav className="side" aria-label="Main menu">
      <div className="brand"><span><Icon name="fire" size={22} /></span><div><b>Urban Tandoor</b><small>Staff</small></div></div>
      <Groups path={path} />
    </nav>
  );
}

/** The heading of a page: the name of its group, the screens of that group as tabs, and a place for the screen's buttons. */
function Head({ path, slot }: { path: string; slot: (e: HTMLElement | null) => void }) {
  const { go } = useShared(), count = useCount(), here = useRef<HTMLButtonElement>(null);
  const group = useGroups().find((g) => g.items.some((i) => i.path === path)), tabs = group ? tabsOf(group) : [];
  useEffect(() => { const t = here.current, box = t?.parentElement; if (t && box) box.scrollLeft = t.offsetLeft - (box.clientWidth - t.offsetWidth) / 2; }, [path]);
  return (
    <header className="page-head">
      <h1>{tabs.length > 1 ? group!.label : tabs[0]?.label}</h1><div className="actions" ref={slot} />
      {tabs.length > 1 && <nav className="section-tabs" aria-label={`${group!.label}: screens`}>{tabs.map((i) => <button key={i.path} type="button" ref={i.path === path ? here : undefined} aria-current={i.path === path ? "page" : undefined} onClick={() => go(i.path)}>
        {i.label}{count(i.badge) > 0 && <b className="count" aria-label={`${count(i.badge)} waiting`}>{count(i.badge)}</b>}</button>)}</nav>}
    </header>
  );
}

function TopBar({ change, alerts, out }: { change: (id: string) => void; alerts: Alert[]; out: () => void }) {
  const { me, branch, frame, go } = useShared(), sound = useSound();
  const [window_, setWindow] = useState<"alerts" | "me" | "find" | null>(null), [seen, setSeen] = useState(0), may = useMay();
  const fresh = alerts.filter((a) => a.id > seen).length;
  const d = frame?.day, since = d ? (d.minutes > 1440 ? `${day(d.opened_at).replace(/ \d+$/, "")}, ${clock(d.opened_at)}` : clock(d.opened_at)) : "";
  return (
    <header className="topbar">
      <label className="branch"><Icon name="pin" /><span className="hidden">Branch</span>
        <select value={branch.id} onChange={(e) => change(e.target.value)} disabled={me.branches.length < 2}>{me.branches.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}</select></label>
      {frame && (frame.accepting ? <span className="shop"><i />Taking orders</span> : <Pill tone="bad" icon="pause">{frame.shop_text}</Pill>)}
      {frame && (d && d.minutes <= 1440 ? <span className="muted day-open">Day open since {since}</span> : <Pill tone="bad" icon="clock">{d ? `Day open since ${since}` : "Day not started"}</Pill>)}
      <span className="grow" />
      {may("orders.view") && !frame?.start_day_first && <Button icon="search" className="find" aria-label="Find an order" onClick={() => setWindow("find")}>Order, bill, name or phone</Button>}
      <Button icon="bell" aria-label={`Alerts, ${fresh} new`} onClick={() => { setWindow("alerts"); setSeen(alerts[0]?.id ?? 0); }}>{fresh > 0 && <b className="count dark">{fresh}</b>}</Button>
      <button type="button" className="me" aria-label={`${me.user.name}, ${me.user.role_label}: my account`} onClick={() => setWindow("me")}>
        <b>{me.user.name.split(/\s+/).slice(0, 2).map((w) => w[0]).join("").toUpperCase()}</b><span><strong>{me.user.name}</strong><small>{me.user.role_label}</small></span></button>
      {window_ === "alerts" && <Dialog title="Alerts" onClose={() => setWindow(null)}>
        <label className="toggle"><span><b>Sound</b><small className="muted">A ding-dong for new orders, a soft tone for bookings. Keep this page open.</small></span>
          <input type="checkbox" role="switch" checked={sound.on} onChange={(e) => sound.set(e.target.checked)} /></label>
        <Button icon="sound" onClick={() => ring("order")}>Test the sound</Button>
        {!alerts.length && <p className="muted">Nothing new since you opened this page.</p>}
        <div className="list">{alerts.map((a) => <button key={a.id} type="button" className="list-row link" onClick={() => { setWindow(null); go(ALERT_SCREEN[a.kind] ?? "home"); }}><span>{a.text}</span><small className="muted">{a.at}</small></button>)}</div>
      </Dialog>}
      {window_ === "find" && <Suspense fallback={null}><FindOrder onClose={() => setWindow(null)} /></Suspense>}
      {window_ === "me" && <MyAccount onClose={() => setWindow(null)} out={out} />}
    </header>
  );
}

function MyAccount({ onClose, out }: { onClose: () => void; out: (reason?: string) => void }) {
  const { me } = useShared();
  const [f, set] = useForm({ old: "", new: "", again: "" }), [error, setError] = useState<string | null>(null);
  const save = async () => {
    if (f.new !== f.again) return setError("The two new PINs are different.");
    try { await call("/auth/pin", { old_pin: f.old, new_pin: f.new }); out("Your PIN is changed. Log in with the new one."); } catch (e) { setError((e as Error).message); }
  };
  return (
    <Dialog title={me.user.name} onClose={onClose}>
      <p className="muted">{me.user.role_label}{me.user.username && ` · username ${me.user.username}`}</p>
      <Button icon="logout" kind="main" wide onClick={() => out()}>Log out</Button>
      {me.user.username && <details><summary>Change my PIN</summary><div className="stack">
        {error && <Note tone="bad">{error}</Note>}
        <Text label="Current PIN" type="password" value={f.old} onChange={set("old")} autoComplete="current-password" />
        <Text label="New PIN" type="password" value={f.new} onChange={set("new")} autoComplete="new-password" />
        <Text label="New PIN again" type="password" value={f.again} onChange={set("again")} autoComplete="new-password" />
        <Button onClick={save} disabled={!f.old || !f.new}>Change PIN</Button><small className="muted">You are logged out everywhere afterwards.</small></div></details>}
    </Dialog>
  );
}

/** Phones: the four most used screens of this role, and More for everything else. */
function BottomBar({ path: at }: { path: string }) {
  const path = findItem(at)?.hidden ? "board" : at;                          // screens that a button on the board opens
  const { frame, go } = useShared(), may = useMay();
  const [more, setMore] = useState(false);
  const WISH: [string, string, IconName][] = [["board", "Orders", "orders"], ["floor", "Floor", "chair"], ["bills", "Bills", "cash"], ["reservations", "Bookings", "book"], ["stock", "Stock", "stock"], ["stock-count", "Count", "check"], ["chats", "Chats", "chat"]];
  const mine = WISH.filter(([p]) => may(...findItem(p)!.may)).slice(0, 3);
  const here = path === "home" || mine.some(([p]) => p === path);
  return (
    <nav className="bottom" aria-label="Quick menu">
      {([["home", "Home", "home"], ...mine] as [string, string, IconName][]).map(([p, label, icon]) => {
        const n = (frame?.badges?.[findItem(p)?.badge ?? ""] as number) || 0;
        return <button key={p} type="button" aria-current={p === path ? "page" : undefined} onClick={() => go(p)}><span><Icon name={icon} size={22} />{n > 0 && <b className="count">{n}</b>}</span>{label}</button>;
      })}
      <button type="button" aria-current={here ? undefined : "page"} onClick={() => setMore(true)}><Icon name="menu" size={22} />More</button>
      {more && <Dialog title="All screens" onClose={() => setMore(false)}><div className="drawer"><Groups path={at} onPick={() => setMore(false)} /></div></Dialog>}
    </nav>
  );
}

/** The only screen a cashier has before the day is started. */
function StartDay() {
  const { branch, bump, say } = useShared(), [cash, setCash] = useState("5000"), [busy, setBusy] = useState(false);
  const start = async () => {
    setBusy(true);
    try { say((await call(`/dash/${branch.id}/do/day.start`, { opening_float: Number(cash) || 0 })).message, "ok"); bump(); } catch (e) { say((e as Error).message, "bad"); }
    setBusy(false);
  };
  return (
    <div className="narrow stack"><h1>Start the day</h1><p className="muted">Count the cash in the drawer. Your other screens open after that.</p>
      <div className="card stack"><Num label="Opening cash in the drawer (PKR)" value={cash} onChange={setCash} /><Button kind="main" icon="play" busy={busy} onClick={start}>Start day</Button></div></div>
  );
}
