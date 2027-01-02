// MY ACCOUNT: saved addresses, past orders with "Dobara", offers on/off, change PIN, log out, "Forget me".
import { useEffect, useRef, useState } from "react";
import { api, rs } from "../api.js";
import { useApp } from "../state.jsx";
import { OrderBar, TitleBar } from "../components/ui.jsx";
import { Trash } from "../components/Icons.jsx";

const day = (iso) => (iso ? new Date(iso).toLocaleDateString("en-PK", { day: "numeric", month: "short" }) : "");

const KIND = { earn: "Order se mile", bonus: "Bonus", use: "Use kiye", back: "Wapas mile", correction: "Bill badalne par", spin: "Wheel", stamp: "Dost ka extra stamp", unstamp: "Stamp wapas (bill cancel)" };

// Loyalty points (docs/LOYALTY.md): balance, the way to the next bonus, how it works, the last changes.
function PointsCard({ p }) {
  const [open, setOpen] = useState(false);
  const bonusOn = p.orders_to_bonus != null && p.bonus_points > 0;
  const done = bonusOn ? p.bonus_every - p.orders_to_bonus : 0;
  return (
    <section className="box warm stack points" aria-label="Points" style={{ gap: 10 }}>
      <div>
        <div className="label">🎁 Mere points</div>
        <div className="points-n">{p.points.toLocaleString("en-PK")}</div>
        <div className="muted">
          {p.locked ? "Yeh points WhatsApp se mile thay. Kholne ke liye isi number se humein WhatsApp pe ek message bhejein."
            : !p.enabled ? "Points abhi band hain. Aap ka balance mehfooz hai."
            : p.points >= p.min_points ? `Agle order pe ${rs(p.points)} tak ki bachat, checkout pe use karein.`
              : `${p.min_points} points se use kar sakte hain. 1 point = Rs. 1.`}
        </div>
      </div>
      {p.enabled && bonusOn && (
        <div>
          <div className="points-bar" role="img" aria-label={`${done} of ${p.bonus_every} orders`}><span style={{ width: `${(done / p.bonus_every) * 100}%` }} /></div>
          <div className="muted" style={{ marginTop: 4 }}>
            {p.orders_to_bonus} aur {p.orders_to_bonus === 1 ? "order" : "orders"}, phir <strong>{p.bonus_points} bonus points</strong>
          </div>
        </div>
      )}
      <button type="button" className="btn ghost" aria-expanded={open} onClick={() => setOpen(!open)}>{open ? "Band karein" : "Tafseel dekhein"}</button>
      {open && (
        <>
          <ul className="muted" style={{ margin: 0, paddingLeft: 18 }}>
            <li>Khane ke har Rs. {p.pkr_per_point} pe 1 point. 1 point = Rs. 1.</li>
            <li>Points order mukammal hone ke baad milte hain (delivery charge pe nahi).</li>
            <li>Ek order ke khane ka zyada se zyada {p.max_percent}% points se de sakte hain.</li>
            {bonusOn && <li>Bonus ke liye Rs. {p.bonus_min_order_pkr} ya zyada ka order gina jata hai.</li>}
          </ul>
          {p.history.map((h, i) => (
            <div className="line-sum" key={i}>
              <span>{KIND[h.kind] || h.kind} <span className="muted">{h.order_no || h.bill_no} · {day(h.at)}</span></span>
              <strong>{h.kind === "stamp" ? "1 stamp" : h.kind === "unstamp" ? "−1 stamp" : `${h.points > 0 ? "+" : "−"}${Math.abs(h.points)}`}</strong>
            </div>
          ))}
        </>
      )}
    </section>
  );
}

export default function Account() {
  const app = useApp();
  const me = app.me;
  const leaving = useRef(false);                   // logging out or deleting: go to the chat, not to the login page
  const [panel, setPanel] = useState(null);       // "pin" | "forget" | null
  const [pins, setPins] = useState({ old: "", next: "", forget: "" });
  const [error, setError] = useState(null);
  const [offersOn, setOffersOn] = useState(null);  // the offers box while it is being saved
  useEffect(() => { if (!me && !app.account && !leaving.current) app.swap("/login"); }, [me, app.account]);   // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { app.loadMe(); }, []);                                              // eslint-disable-line react-hooks/exhaustive-deps
  if (!me) return <div className="screen"><TitleBar title="Mera account" /><div className="center"><div className="spinner" /></div></div>;

  const removeAddress = async (id) => {
    try { await api.removeAddress(id); await app.loadMe(); } catch (e) { app.toast(e.message, "error"); }
  };
  const changePin = async (e) => {
    e.preventDefault();
    setError(null);
    try {
      await api.changePin(pins.old, pins.next);
      app.toast("PIN badal gaya.");
      setPanel(null);
      setPins({ old: "", next: "", forget: "" });
    } catch (err) { setError(err.message); }
  };
  const forget = async (e) => {
    e.preventDefault();
    setError(null);
    try {
      leaving.current = true;
      await app.forgetMe(pins.forget);
      app.toast("Account delete ho gaya.");
      app.go("/");
    } catch (err) { leaving.current = false; setError(err.message); }
  };
  const offers = { ...(me.marketing || { ok: false }), ...(offersOn !== null ? { ok: offersOn } : {}) };
  const toggleOffers = async (e) => {
    const ok = e.target.checked;
    setOffersOn(ok);                                  // the box changes at once; put back if the API says no
    try {
      await api.setOffers(ok);
      await app.loadMe();
      app.toast(ok ? "Offers on: naye deals aap ko bhejenge." : "Offers band ho gaye.");
    } catch (err) {
      app.toast(err.message, "error");
    }
    setOffersOn(null);
  };
  const digits = (k) => (e) => setPins({ ...pins, [k]: e.target.value.replace(/\D/g, "") });

  return (
    <div className="screen">
      <TitleBar title="Mera account" to="/" />
      <main className="scroll" style={{ gap: 20 }}>
        <div style={{ display: "flex", alignItems: "center", gap: 14 }}>
          <div className="avatar" style={{ width: 56, height: 56, borderRadius: 28, fontSize: 22 }}>{me.name.trim()[0].toUpperCase()}</div>
          <div>
            <div style={{ fontWeight: 600, fontSize: 20 }}>Welcome back, {me.name.split(" ")[0]}</div>
            <div className="muted" style={{ fontSize: 14 }}>{me.phone_masked} · {me.orders.length} {me.orders.length === 1 ? "order" : "orders"}</div>
          </div>
        </div>

        {me.loyalty && (me.loyalty.enabled || me.loyalty.points > 0) && <PointsCard p={me.loyalty} />}

        <section>
          <div className="section-head" style={{ marginBottom: 8 }}>
            <h2>Saved addresses</h2>
            <span className="muted">{me.addresses.length} of {app.settings?.max_addresses || 3}</span>
          </div>
          {me.addresses.length === 0 && <p className="muted">Pehli delivery ke baad address yahan save ho jayega.</p>}
          {me.addresses.length > 0 && (
            <div className="card">
              {me.addresses.map((a) => (
                <div className="card-row" key={a.id} style={{ paddingRight: 6 }}>
                  <div style={{ flex: 1, fontSize: 14 }}>
                    <strong>{a.label || "Address"}</strong><br />
                    <span className="muted">{a.address}{a.landmark ? ` · ${a.landmark}` : ""}</span>
                  </div>
                  <button className="icon-btn round" style={{ background: "none" }} onClick={() => removeAddress(a.id)} aria-label={`Remove ${a.address}`}>
                    <Trash />
                  </button>
                </div>
              ))}
            </div>
          )}
        </section>

        <section className="stack" style={{ gap: 8 }}>
          <h2 style={{ margin: 0, font: "600 21px/1.25 var(--serif)" }}>Pichle orders</h2>
          {me.orders.length === 0 && <p className="muted" style={{ margin: 0 }}>Login karke order karein, woh yahan dikhenge.</p>}
          {me.orders.map((o) => (
            <div className="box" key={o.order_no} style={{ display: "flex", alignItems: "center", gap: 12, padding: "10px 10px 10px 14px" }}>
              <button style={{ flex: 1, minWidth: 0, textAlign: "left", background: "none", border: "none", padding: 0, fontSize: 14 }}
                      onClick={() => app.go(`/order/${o.order_no}`)}>
                <strong>{o.items.slice(0, 2).join(", ")}{o.items.length > 2 ? "…" : ""}</strong><br />
                <span className="muted">{day(o.placed_at)} · {rs(o.total_pkr)} · {o.status_text}</span>
                {o.bill && <><br /><span className="muted">🧾 Bill {o.bill.status_label.toLowerCase()}</span></>}
              </button>
              {o.bill && (
                <button className="pill-add" style={{ background: "var(--bubble)" }} onClick={() => app.go(`/receipt/${o.order_no}`)}>
                  Receipt
                </button>
              )}
              <button className="pill-add" onClick={() => { app.reorder(o.order_no); }} disabled={app.busy}>Dobara</button>
            </div>
          ))}
        </section>

        <section className="box stack" style={{ gap: 4 }}>
          <label className="check">
            <input type="checkbox" checked={!!offers.ok} onChange={toggleOffers} />
            Mujhe offers aur naye deals bhejein (SMS / WhatsApp). Kabhi bhi band kar sakte hain.
          </label>
          {offers.ok && offers.at && <div className="muted" style={{ fontSize: 13 }}>On since {day(offers.at)}. Order updates hamesha aate rahenge.</div>}
        </section>

        <section className="stack" style={{ gap: 6 }}>
          <button className="btn outline" onClick={() => { setPanel(panel === "pin" ? null : "pin"); setError(null); }}>PIN badlein</button>
          {panel === "pin" && (
            <form className="box stack" onSubmit={changePin}>
              <label className="field">Purana PIN<input className="input pin" type="password" inputMode="numeric" maxLength={6} required value={pins.old} onChange={digits("old")} autoComplete="current-password" /></label>
              <label className="field">Naya PIN<input className="input pin" type="password" inputMode="numeric" maxLength={6} minLength={4} required value={pins.next} onChange={digits("next")} autoComplete="new-password" /></label>
              {error && <div className="alert" role="alert">{error}</div>}
              <button className="btn">PIN save karein</button>
            </form>
          )}
          <button className="btn outline" onClick={async () => { leaving.current = true; await app.logout(); app.go("/"); }}>Log out</button>
          <button className="btn danger" onClick={() => { setPanel(panel === "forget" ? null : "forget"); setError(null); }}>
            Forget me — account aur addresses delete karein
          </button>
          {panel === "forget" && (
            <form className="box stack" onSubmit={forget}>
              <p style={{ margin: 0, fontSize: 14 }}>
                Account, saved addresses aur logins delete ho jayenge. Orders restaurant ke record mein rehte hain, lekin aap ke account se nahi jude rahenge.
              </p>
              <label className="field">Tasdeeq ke liye PIN
                <input className="input pin" type="password" inputMode="numeric" maxLength={6} required value={pins.forget} onChange={digits("forget")} autoComplete="current-password" />
              </label>
              {error && <div className="alert" role="alert">{error}</div>}
              <button className="btn" style={{ background: "var(--danger)" }}>Haan, delete karein</button>
            </form>
          )}
          <button className="btn ghost" onClick={async () => { await app.newChat(); app.go("/"); }}>Nayi chat shuru karein</button>
        </section>
      </main>
      <OrderBar />
    </div>
  );
}
