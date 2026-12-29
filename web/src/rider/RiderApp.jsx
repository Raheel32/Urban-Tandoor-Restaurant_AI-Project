// THE RIDERS' SCREEN: #/rider on the customer app's address (docs/RIDERS.md). Its own small app with its own login, so a
// rider never needs the staff app and never sees a customer's cart. Every button answers with the whole new board.
import { useCallback, useEffect, useRef, useState } from "react";
import { API_URL, ApiError, rs, store } from "../api.js";
import { Flame, Phone } from "../components/Icons.jsx";

const TOKEN = "ut_rider_token";
const POLL_SECONDS = 15;

async function call(method, path, body) {
  const token = store.get(TOKEN);
  let response;
  try {
    response = await fetch(`${API_URL}/rider${path}`, {
      method, body: body ? JSON.stringify(body) : undefined,
      headers: { "Content-Type": "application/json", ...(token ? { Authorization: `Bearer ${token}` } : {}) },
    });
  } catch {
    throw new ApiError("Internet nahi chal raha. Dobara koshish karein.", 0);
  }
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new ApiError(typeof data.detail === "string" ? data.detail : "Kuch ghalat ho gaya. Dobara koshish karein.", response.status);
  }
  return data;
}

const tel = (n) => `tel:${String(n || "").replace(/[^\d+]/g, "")}`;
const map = (o) => `https://www.google.com/maps/search/?api=1&query=${encodeURIComponent([o.address, o.area, "Karachi"].filter(Boolean).join(", "))}`;

export default function RiderApp() {
  const [inside, setInside] = useState(!!store.get(TOKEN));
  const leave = useCallback(() => { store.set(TOKEN, null); setInside(false); }, []);
  useEffect(() => { document.title = "Rider · Urban Tandoor"; }, []);
  return <div className="app rider">{inside ? <Board onLeave={leave} /> : <Login onIn={() => setInside(true)} />}</div>;
}

function Login({ onIn }) {
  const [who, setWho] = useState("");
  const [pin, setPin] = useState("");
  const [error, setError] = useState(null);
  const [working, setWorking] = useState(false);
  const submit = async (e) => {
    e.preventDefault();
    setWorking(true); setError(null);
    try {
      store.set(TOKEN, (await call("POST", "/login", { who: who.trim(), pin })).token);
      onIn();
    } catch (err) {
      setError(err.message); setPin(""); setWorking(false);
    }
  };
  return (
    <div className="screen">
      <main className="scroll" style={{ padding: "40px 24px" }}>
        <div className="logo" style={{ width: 56, height: 56, color: "#fff" }}><Flame size={30} /></div>
        <h1 style={{ margin: 0, fontSize: 28 }}>Rider login</h1>
        <form className="stack" onSubmit={submit}>
          <label className="field">Phone number ya naam
            <input className="input" required minLength={2} maxLength={60} autoComplete="username" placeholder="0300 1234567"
                   value={who} onChange={(e) => setWho(e.target.value)} />
          </label>
          <label className="field">PIN
            <input className="input pin" required type="password" inputMode="numeric" maxLength={6} autoComplete="current-password"
                   value={pin} onChange={(e) => setPin(e.target.value.replace(/\D/g, ""))} />
          </label>
          {error && <div className="alert" role="alert">{error}</div>}
          <button className="btn" disabled={working}>{working ? "Ek second…" : "Login"}</button>
        </form>
        <p className="muted">PIN bhool gaye? Manager se naya PIN lein.</p>
      </main>
    </div>
  );
}

function Board({ onLeave }) {
  const [board, setBoard] = useState(null);
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);
  const acting = useRef(false);                       // an old answer must not overwrite the result of a button
  const seen = useRef(null);

  const show = useCallback((b) => {
    const now = [...b.ready, ...b.mine].map((o) => o.order_no);
    if (seen.current && now.some((n) => !seen.current.includes(n))) navigator.vibrate?.([200, 100, 200]);   // something new
    seen.current = now;
    setBoard(b);
  }, []);
  const failed = useCallback((e) => { if (e.status === 401) onLeave(); else setError(e.message); }, [onLeave]);

  useEffect(() => {
    const load = async () => {
      if (acting.current || document.visibilityState !== "visible") return;
      try {
        const b = await call("GET", "/board");
        if (!acting.current) { show(b); setError((old) => (old?.startsWith("Internet") ? null : old)); }
      } catch (e) { failed(e); }
    };
    load();
    const timer = setInterval(load, POLL_SECONDS * 1000);
    document.addEventListener("visibilitychange", load);
    return () => { clearInterval(timer); document.removeEventListener("visibilitychange", load); };
  }, [show, failed]);

  const act = async (order, what, body) => {
    acting.current = true; setBusy(true); setError(null);
    try {
      show(await call("POST", `/orders/${encodeURIComponent(order.order_no)}/${what}`, body || {}));
    } catch (e) {
      failed(e);
      if (e.status !== 401 && e.status !== 0) call("GET", "/board").then(show).catch(() => {});
    } finally {
      acting.current = false; setBusy(false);
    }
  };
  const logout = async () => {
    if (!window.confirm("Log out karna hai?")) return;
    call("POST", "/logout").catch(() => {});
    onLeave();
  };

  if (!board) {
    return <div className="center">{error ? <p className="alert" role="alert">{error}</p> : <div className="spinner" aria-label="Loading" />}</div>;
  }
  const road = board.mine.filter((o) => o.status === "OUT_FOR_DELIVERY");
  const packed = board.mine.filter((o) => o.status === "READY");
  return (
    <div className="screen">
      <header className="header rider-head">
        <div style={{ flex: 1 }}><strong>{board.rider.name}</strong><div className="muted">Urban Tandoor rider</div></div>
        <div className="rider-cash"><span>Aap ke paas cash</span><strong>{rs(board.cash_pkr)}</strong></div>
      </header>
      <main className="scroll">
        {error && <div className="alert" role="alert">{error}</div>}
        {road.length > 0 && <h2>Raste mein ({road.length})</h2>}
        {road.map((o) => <OrderCard key={o.order_no} o={o} busy={busy} act={act} />)}
        {packed.length > 0 && <h2>Aap ke orders, tayyar ({packed.length})</h2>}
        {packed.map((o) => <OrderCard key={o.order_no} o={o} busy={busy} act={act} />)}
        <h2>Naye orders ({board.ready.length})</h2>
        {board.ready.length === 0 && <p className="muted">Abhi koi order tayyar nahi. Naya order aate hi yahan dikhega.</p>}
        {board.ready.map((o) => <OrderCard key={o.order_no} o={o} busy={busy} act={act} free />)}
        <h2>Aaj pohanchaye ({board.today.length})</h2>
        {board.today.length > 0 && (
          <div className="card">
            {board.today.map((t) => (
              <div className="card-row" key={t.order_no}>
                <div style={{ flex: 1 }}><strong>{t.order_no}</strong><div className="muted">{t.at}{t.area ? ` · ${t.area}` : ""}</div></div>
                <div style={{ textAlign: "right" }}>
                  {t.amount > 0 ? rs(t.amount) : "Paid"}
                  <div className="muted">{t.money === "with_rider" ? "cash aap ke paas" : t.money === "card_slip" ? "slip jama karein" : t.money === "online_check" ? "counter payment check karega" : "jama ho gaya"}</div>
                </div>
              </div>
            ))}
          </div>
        )}
        {(board.cash_pkr > 0 || board.card_slips > 0) && (
          <div className="note">Counter par jama karein: <strong>{rs(board.cash_pkr)}</strong> cash{board.card_slips > 0 ? ` aur ${board.card_slips} card slip` : ""}.</div>
        )}
        <div className="row">
          {board.restaurant_phone && <a className="btn outline" href={tel(board.restaurant_phone)}><Phone />Restaurant</a>}
          <button className="btn outline" onClick={logout}>Log out</button>
        </div>
      </main>
    </div>
  );
}

function OrderCard({ o, busy, act, free }) {
  const out = o.status === "OUT_FOR_DELIVERY";
  const deliver = (took) => {
    const words = took === "cash" ? `${rs(o.due_pkr)} cash mil gaya?` : took === "card" ? `${rs(o.due_pkr)} card se ho gaya?` : took === "online" ? `Customer ke phone par ${rs(o.due_pkr)} ki payment successful nazar aayi?` : "Order pohancha diya?";
    if (window.confirm(words)) act(o, "deliver", took ? { took } : {});
  };
  return (
    <article className={`rider-order${out ? " out" : ""}`}>
      <div className="rider-top">
        <strong>{o.order_no}</strong>
        <span className={`rider-due${o.due_pkr ? "" : " paid"}`}>{o.due_pkr ? `${rs(o.due_pkr)} lena hai` : "Paid, kuch nahi lena"}</span>
      </div>
      {o.customer && <div className="rider-who">{o.customer}</div>}
      <div>{o.address}{o.area ? <span className="muted"> · {o.area}</span> : null}</div>
      {o.landmark && <div>📍 {o.landmark}</div>}
      {o.instructions && <div className="note">{o.instructions}</div>}
      <details><summary>{o.items.length} {o.items.length === 1 ? "item" : "items"}</summary>
        <ul>{o.items.map((i) => <li key={i}>{i}</li>)}</ul>{o.note && <p className="muted">Note: {o.note}</p>}</details>
      {o.payment_waiting && <div className="note">💳 Online payment abhi check nahi hui. Counter se poochein.</div>}
      {!free && (
        <div className="row">
          <a className="btn outline" href={tel(o.phone)}><Phone />Call</a>
          <a className="btn outline" href={map(o)} target="_blank" rel="noopener">🗺️ Map</a>
        </div>
      )}
      {free && <button className="btn" disabled={busy} onClick={() => act(o, "take")}>Main le jaunga</button>}
      {!free && !out && (
        <>
          <button className="btn" disabled={busy || o.payment_waiting} onClick={() => act(o, "start")}>🏍️ Nikal gaya</button>
          <button className="btn ghost" disabled={busy} onClick={() => act(o, "release")}>Wapas karein</button>
        </>
      )}
      {out && !o.due_pkr && <button className="btn" disabled={busy} onClick={() => deliver()}>✅ Pohancha diya</button>}
      {out && o.due_pkr > 0 && (
        <>
          {o.raast && (
            <details><summary>📲 Raast QR dikhayein</summary>
              <div style={{ textAlign: "center" }}><img src={o.raast.image} alt={`Raast QR code, ${rs(o.raast.amount)}`} style={{ width: 230, height: 230, maxWidth: "100%" }} />
                <div><strong>{rs(o.raast.amount)}</strong> · {o.raast.title}</div>
                <button className="btn outline" disabled={busy} onClick={() => deliver("online")}>Raast se diya</button></div>
            </details>
          )}
          <button className={`btn${o.pays_with === "card" ? " outline" : ""}`} disabled={busy} onClick={() => deliver("cash")}>💵 Cash mila {rs(o.due_pkr)}</button>
          <button className={`btn${o.pays_with === "card" ? "" : " outline"}`} disabled={busy} onClick={() => deliver("card")}>💳 Card se diya</button>
        </>
      )}
    </article>
  );
}
