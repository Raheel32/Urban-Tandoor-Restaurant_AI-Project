// LIVE ORDER TRACKING: asks the API again every 15 seconds ("polling") until the order is finished.
import { useCallback, useEffect, useState } from "react";
import { api, rs } from "../api.js";
import { useApp } from "../state.jsx";
import { Header } from "../components/ui.jsx";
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

            <section className="box" style={{ fontSize: 14 }}>
              {order.delivery_address && <div style={{ fontWeight: 800 }}>{order.delivery_address}</div>}
              {order.delivery_area && <div className="muted">{order.delivery_area}{order.delivery_minutes ? ` · delivery takreeban ${order.delivery_minutes} minute` : ""}</div>}
              {order.table_no && <div style={{ fontWeight: 800 }}>Table {order.table_no}</div>}
              <div className="muted">
                {order.landmark ? `📍 ${order.landmark} · ` : ""}{order.items.length} {order.items.length === 1 ? "item" : "items"} · {rs(order.total_pkr)}
                {order.payment ? ` · ${order.payment}` : ""}
              </div>
              <ul style={{ margin: "8px 0 0", paddingLeft: 18 }}>
                {order.items.map((it) => <li key={it}>{it}</li>)}
              </ul>
            </section>
            {order.bill && (
              <button className="bill-row" onClick={() => app.go(`/receipt/${order.order_no}`)}>
                <span>🧾 <strong>Bill {order.bill.bill_no}</strong></span>
                <span className={`stamp ${order.bill.status.toLowerCase()}`}>
                  {order.bill.status === "PAID" ? "Paid" : `${order.bill.status_label} · ${rs(order.bill.balance_pkr)} due`}
                </span>
              </button>
            )}
            {order.phone_check && <div className="note">📞 {order.phone_check}</div>}
            {order.transfer_details && <div className="note"><strong>Online transfer:</strong> {order.transfer_details}</div>}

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
          </>
        )}
      </main>
    </div>
  );
}
