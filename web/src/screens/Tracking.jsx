// LIVE ORDER TRACKING: asks the API again every 15 seconds ("polling") until the order is finished.
import { useCallback, useEffect, useState } from "react";
import { api, rs } from "../api.js";
import { useApp } from "../state.jsx";
import { Header } from "../components/ui.jsx";
import { RatingForm } from "../components/Rating.jsx";
import { PhoneNews } from "../components/PhoneNews.jsx";
import { SpinHint } from "../components/Wheel.jsx";
import { Check, Phone } from "../components/Icons.jsx";

const FINISHED = ["COMPLETED", "CANCELLED", "REJECTED"];
const time = (iso) => (iso ? new Date(iso).toLocaleTimeString("en-PK", { hour: "numeric", minute: "2-digit" }) : "");

export default function Tracking() {
  const app = useApp();
  const no = app.route.param;
  const [order, setOrder] = useState(null);
  const [error, setError] = useState(null);
  const [cancelling, setCancelling] = useState(false);

  const load = useCallback(async () => {
    try {
      setOrder(await api.order(app.sid, no));
      setError(null);
    } catch (e) {
      setError(e.message);
    }
  }, [app.sid, no]);

  useEffect(() => {
    if (!app.sid || !no) return undefined;
    load();
    const timer = setInterval(() => {
      if (document.visibilityState === "visible") load();     // no polling while the phone is locked
    }, (order?.poll_seconds || 15) * 1000);
    return () => clearInterval(timer);
  }, [app.sid, no, load, order?.poll_seconds]);
  const finished = order && FINISHED.includes(order.status);
  useEffect(() => { if (finished) app.loadMe(); }, [finished]);   // eslint-disable-line react-hooks/exhaustive-deps

  const cancel = async () => {
    if (!window.confirm("Order cancel karna hai?")) return;
    setCancelling(true);
    try {
      setOrder(await api.cancel(app.sid, no));
      app.toast("Order cancel ho gaya.");
    } catch (e) {
      app.toast(e.message, "error");
    } finally {
      setCancelling(false);
    }
  };

  return (
    <div className="screen">
      <Header />
      <main className="scroll">
        {error && !order && (
          <div className="center">
            <p className="alert" role="alert">{error}</p>
            <button className="btn outline" onClick={() => app.go("/")}>Wapas</button>
          </div>
        )}
        {!order && !error && <div className="center"><div className="spinner" aria-label="Loading" /></div>}
        {order && (
          <>
            <div className={`hero${order.ended ? " ended" : ""}`} aria-live="polite">
              <div className="small">Order {order.order_no}</div>
              <div className="big">{order.status_text}</div>
              <div className="small" style={{ marginTop: 4 }}>
                {order.type} · {order.branch}
                {order.kitchen_estimate_minutes && !finished ? ` · Andaazan ${order.kitchen_estimate_minutes} minute` : ""}
                {order.pickup_time ? ` · Ready by ${order.pickup_time}` : ""}
              </div>
            </div>

            {order.ended ? (
              order.reason && <div className="note">Wajah: {order.reason}</div>
            ) : (
              <ol className="steps" aria-label="Order progress">
                {order.steps.map((st, i) => (
                  <li key={st.status} className={`step ${st.state}`} aria-current={st.state === "current" ? "step" : undefined}>
                    <div className="rail">
                      <span className="bullet">{st.state === "done" && <Check />}</span>
                      {i < order.steps.length - 1 && <span className="bar" />}
                    </div>
                    <div className="txt">
                      <strong>{st.label}</strong>
                      {st.at && <div className="muted">{time(st.at)}</div>}
                      {st.state === "current" && !st.at && <div className="muted">Abhi</div>}
                    </div>
                  </li>
                ))}
              </ol>
            )}

            {!finished && <PhoneNews orderNo={order.order_no} />}
            {order.rider && (
              <div className="box rider-line">
                <div style={{ flex: 1 }}><span className="muted">Aap ka rider</span><br /><strong>{order.rider.name}</strong></div>
                <a className="btn small" href={`tel:${order.rider.phone.replace(/[^\d+]/g, "")}`}><Phone />Call karein</a>
              </div>
            )}
            {order.rating && <RatingForm order={order} onSaved={setOrder} />}
            <SpinHint when={order.status === "COMPLETED"} />

            <section className="box" style={{ fontSize: 14 }}>
              {order.delivery_address && <div style={{ fontWeight: 600 }}>{order.delivery_address}</div>}
              {order.delivery_area && <div className="muted">{order.delivery_area}{order.delivery_minutes ? ` · delivery takreeban ${order.delivery_minutes} minute` : ""}</div>}
              {order.table_no && <div style={{ fontWeight: 600 }}>Table {order.table_no}</div>}
              <div className="muted">
                {order.landmark ? `📍 ${order.landmark} · ` : ""}{order.items.length} {order.items.length === 1 ? "item" : "items"} · {rs(order.total_pkr)}
                {order.payment ? ` · ${order.payment}` : ""}
              </div>
              <ul style={{ margin: "8px 0 0", paddingLeft: 18 }}>
                {order.items.map((it) => <li key={it}>{it}</li>)}
              </ul>
            </section>
            {order.promo && <div className="note">🏷️ Code <strong>{order.promo.code}</strong>: {rs(order.promo.amount_pkr)} ki bachat{order.ended ? ". Order nahi hua, is liye code dobara use ho sakta hai" : ""}.</div>}
            {order.points && (order.points.used > 0 || order.points.earned > 0) && (
              <div className="note">
                🎁 {order.points.earned > 0
                  ? <>Is order se aap ko <strong>{order.points.earned + order.points.bonus} points</strong> mile{order.points.bonus > 0 ? ` (${order.points.bonus} bonus)` : ""}.</>
                  : <><strong>{order.points.used} points</strong> {order.ended ? "aap ko wapas mil gaye." : `use hue: ${rs(order.points.used)} ki bachat.`}</>}
              </div>
            )}
            {order.bill && (
              <button className="bill-row" onClick={() => app.go(`/receipt/${order.order_no}`)}>
                <span>🧾 <strong>Bill {order.bill.bill_no}</strong></span>
                <span className={`stamp ${order.bill.status.toLowerCase()}`}>
                  {order.bill.status === "PAID" ? "Paid" : `${order.bill.status_label} · ${rs(order.bill.balance_pkr)} due`}
                </span>
              </button>
            )}
            {order.phone_check && <div className="note">📞 {order.phone_check}</div>}
            {order.raast && (
              <section className="box stack" aria-label="QR se payment" style={{ gap: 8, textAlign: "center", alignItems: "center" }}>
                <h2 className="label" style={{ margin: 0 }}>Bank app se pay karein (Raast)</h2>
                <img src={order.raast.image} alt={`Raast QR code, ${rs(order.raast.amount)}`} style={{ width: 220, height: 220, maxWidth: "100%" }} />
                <strong>{rs(order.raast.amount)}</strong>
                <p className="muted" style={{ margin: 0 }}>Naam check karein: <b>{order.raast.title}</b><br />Isi phone se pay karna ho to screenshot le kar bank app mein scan karein. Note mein {order.order_no} likh dein.<br />Paise aane par staff order aage barhaye ga.</p>
              </section>
            )}
            {order.raast_later && <div className="note">💳 Restaurant ki call ke baad payment ka QR code yahin nazar aaye ga. Abhi paise na bhejein.</div>}
            {order.transfer_details && !order.raast && !order.raast_later && <div className="note"><strong>Online transfer:</strong> {order.transfer_details}</div>}

            <div className="row">
              {app.settings?.restaurant_phone && (
                <a className="btn outline" href={`tel:${app.settings.restaurant_phone.replace(/[^\d+]/g, "")}`}>
                  <Phone />Call karein
                </a>
              )}
              <button className="btn" onClick={() => app.go("/")}>Chat pe wapas</button>
            </div>
            {order.can_cancel && (
              <button className="btn danger" onClick={cancel} disabled={cancelling}>Order cancel karein</button>
            )}
            <Complaint order={order} onSaved={setOrder} />
          </>
        )}
      </main>
    </div>
  );
}


// "Masla report karein": one complaint per order; the restaurant's answer (and any credit) shows here (docs/COMPLAINTS.md)
function Complaint({ order, onSaved }) {
  const app = useApp();
  const [open, setOpen] = useState(false);
  const [kind, setKind] = useState("late");
  const [text, setText] = useState("");
  const [error, setError] = useState(null);
  const [saving, setSaving] = useState(false);
  const c = order.complaint;
  if (c && c.status !== "resolved") {
    return <div className="note" role="status">⚠️ <strong>Complaint {c.complaint_no}</strong> · {c.status_label}<br />{c.kind}: “{c.text}”</div>;
  }
  if (c) {
    return (
      <div className="note" role="status">
        ✅ <strong>Complaint {c.complaint_no}: resolved</strong><br />{c.answer}
        {c.credit_pkr > 0 && <><br />🎁 Agle order par <strong>{rs(c.credit_pkr)}</strong> ki chhoot ({c.credit_until} tak). Bill banwate waqt yahi number batayein.</>}
      </div>
    );
  }
  if (order.ended && order.status === "REJECTED") return null;
  if (!open) return <button className="btn outline" onClick={() => setOpen(true)}>Masla report karein</button>;
  const send = async (e) => {
    e.preventDefault();
    setSaving(true); setError(null);
    try {
      onSaved(await api.reportProblem(app.sid, order.order_no, kind, text.trim()));
      setOpen(false);
    } catch (err) {
      setError(err.message);
    } finally {
      setSaving(false);
    }
  };
  return (
    <form className="complaint-form stack" onSubmit={send} aria-label="Report a problem">
      <strong>Kya masla hua?</strong>
      <select className="input" value={kind} onChange={(e) => setKind(e.target.value)}>
        {Object.entries(order.complaint_kinds || {}).map(([k, label]) => <option key={k} value={k}>{label}</option>)}
      </select>
      <textarea className="input" rows={3} maxLength={500} required minLength={5} value={text}
                onChange={(e) => setText(e.target.value)} placeholder="Thora sa batayein kya hua…" />
      {error && <div className="alert" role="alert">{error}</div>}
      <div className="row">
        <button type="button" className="btn outline" onClick={() => setOpen(false)}>Rehne dein</button>
        <button className="btn" disabled={saving || text.trim().length < 5}>{saving ? "Bhej rahe hain…" : "Bhejein"}</button>
      </div>
    </form>
  );
}
