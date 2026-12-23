// TRACK ORDER: order number + the phone number it was placed with -> the live steps. The page asks again by itself while the
// order is on its way. The phone number is never saved, and never put in the page's address.
import { useEffect, useState } from "react";
import { mount } from "../start.jsx";
import { api } from "../api.js";
import { pkr } from "../config.js";
import { ChatLink, Icon, Page, PageHero } from "../ui.jsx";

const time = (iso) => (iso ? new Date(iso).toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit", timeZone: "Asia/Karachi" }) : "");
const ICONS = { PENDING: Icon.clock, CONFIRMED: Icon.flame, READY: Icon.check, OUT_FOR_DELIVERY: Icon.bike, COMPLETED: Icon.home };
const TITLES = { PENDING: "Order received", CONFIRMED: "On the grill", READY: "Ready", OUT_FOR_DELIVERY: "On its way", COMPLETED: "Enjoy your meal",
                 REJECTED: "Order not accepted", CANCELLED: "Order cancelled" };
const PAY = { cash: "cash", card: "card", online: "online transfer" };

function Result({ order, stale }) {
  const over = order.ended || order.status === "COMPLETED";
  return (
    <div aria-live="polite">
      <div className="track-head">
        <div>
          <span className="mono">{order.order_no} · {order.branch} · {order.type}</span>
          <h2>{TITLES[order.status] || order.status_text}</h2>
          <p className="muted">{order.status_text}{order.pickup_time && !over ? ` · pickup at ${order.pickup_time}` : ""}</p>
        </div>
        <span className={`pill ${order.ended ? "bad" : over ? "ok" : "warn"}`}>{stale ? "No connection, trying again" : over ? "Finished" : "Updates by itself"}</span>
      </div>
      {order.ended ? <p className="alert">{order.reason ? `Reason: ${order.reason}` : "This order will not be made."} Questions? Ask us in the chat.</p> : (
        <div className="panel">
          <ol className="track-steps">
            {order.steps.map((s) => {
              const I = s.state === "done" ? Icon.check : ICONS[s.status] || Icon.check;
              return (
                <li key={s.status} className={s.state === "done" ? "done-step" : s.state === "current" ? "now" : ""} aria-current={s.state === "current" ? "step" : undefined}>
                  <I /><strong>{s.label}</strong>
                  <span className="mono">{s.at ? time(s.at) : s.state === "current" ? "In progress" : s.state === "done" ? "Done" : "Next"}</span>
                </li>
              );
            })}
          </ol>
        </div>
      )}
      <div className="track-grid">
        <div className="panel">
          <h2 className="h-md">Order summary</h2>
          <ul className="bill">
            {order.lines.map((ln, i) => <li key={i}><span>{ln.qty} × {ln.item}{ln.size ? ` (${ln.size})` : ""}{ln.add_ons ? ` + ${ln.add_ons.join(", ")}` : ""}</span><span className="mono">{pkr(ln.line_total_pkr)}</span></li>)}
            {order.delivery_fee_pkr != null && <li className="muted"><span>Delivery</span><span className="mono">{order.delivery_fee_pkr ? pkr(order.delivery_fee_pkr) : "Free"}</span></li>}
            {order.points_used > 0 && <li className="muted"><span>Points used</span><span className="mono">−{pkr(order.points_used)}</span></li>}
          </ul>
          <div className="bill-total"><span>Total{order.paid ? " (paid)" : PAY[order.payment] ? ` (${PAY[order.payment]})` : ""}</span><span>{pkr(order.total_pkr)}</span></div>
        </div>
        <div className="panel quiet">
          <Icon.headset />
          <h2 className="h-md">Need to change something?</h2>
          <p className="muted small">Message the {order.branch} branch in the chat to ask about your order or your rider.</p>
          <ChatLink path="/" say={`Order ${order.order_no} ke bare mein staff se baat karni hai`} className="btn btn-red btn-wide">Talk to staff</ChatLink>
        </div>
      </div>
    </div>
  );
}

function Track() {
  const [form, setForm] = useState({ no: "", phone: "" });
  const [asked, setAsked] = useState(null);                // the pair that worked: asked again by itself
  const [order, setOrder] = useState(null);
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);
  const [stale, setStale] = useState(false);

  const find = async (e) => {
    e.preventDefault();
    if (busy) return;
    setBusy(true);
    setError(null);
    try {
      setOrder(await api.track(form.no.trim(), form.phone.trim()));
      setAsked({ no: form.no.trim(), phone: form.phone.trim() });
    } catch (err) {
      setOrder(null);
      setAsked(null);
      setError(err.message);
    } finally {
      setBusy(false);
    }
  };

  const over = !order || order.ended || order.status === "COMPLETED";
  useEffect(() => {
    if (over || !asked) return undefined;
    let alive = true;
    const timer = setInterval(() => {
      if (document.hidden) return;                          // nobody is looking: don't ask
      api.track(asked.no, asked.phone).then((data) => { if (alive) { setOrder(data); setStale(false); } }).catch(() => alive && setStale(true));
    }, Math.max(10, order.poll_seconds || 15) * 1000);
    return () => { alive = false; clearInterval(timer); };
  }, [asked, over]); // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <Page current="/track/">
      <PageHero eyebrow="Live from the kitchen" title="Track your order">
        <p>Your order number is in the chat or the WhatsApp message you got when you ordered.</p>
      </PageHero>
      <div className="wrap track-page" style={{ paddingBottom: 64 }}>
        <form className="panel track-find" onSubmit={find}>
          <label className="field">Order number
            <input value={form.no} onChange={(e) => setForm({ ...form, no: e.target.value })} maxLength={30} autoComplete="off" placeholder="ORD-2026-000012 or 12" required />
          </label>
          <label className="field">Mobile number of the order
            <input value={form.phone} onChange={(e) => setForm({ ...form, phone: e.target.value })} type="tel" inputMode="tel" maxLength={20} autoComplete="tel" placeholder="0300 1234567" required />
          </label>
          <button className="btn btn-red" type="submit" disabled={busy}>{busy ? "Looking…" : "Track order"}</button>
          {error && <p className="alert" role="alert">{error}</p>}
        </form>
        {order && <Result order={order} stale={stale} />}
      </div>
    </Page>
  );
}

mount(Track);
