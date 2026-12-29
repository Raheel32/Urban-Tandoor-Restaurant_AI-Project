// THE BILL / RECEIPT of one order: "Unpaid · Rs X due" as soon as the restaurant makes the bill, "Paid" after payment.
// Download PDF = the phone's own "print / save as PDF". Share = the phone's share menu (WhatsApp, email ...).
// It asks the API again every 15 seconds, so "Unpaid" turns into "Paid" on its own while the screen is open.
import { useCallback, useEffect, useState } from "react";
import { api, rs } from "../api.js";
import { useApp } from "../state.jsx";
import { realSize, TitleBar } from "../components/ui.jsx";
import { Flame } from "../components/Icons.jsx";

const when = (iso) => (iso ? new Date(iso).toLocaleString("en-PK", { day: "numeric", month: "short", year: "numeric",
                                                                  hour: "numeric", minute: "2-digit" }) : "");

export default function Receipt() {
  const app = useApp();
  const no = app.route.param;
  const [bill, setBill] = useState(null);
  const [error, setError] = useState(null);

  const load = useCallback(async () => {
    try {
      setBill(await api.receipt(app.sid, no));
      setError(null);
    } catch (e) {
      setError(e.message);
    }
  }, [app.sid, no]);
  useEffect(() => {
    if (!app.sid || !no) return undefined;
    load();
    const timer = setInterval(() => { if (document.visibilityState === "visible") load(); }, 15000);
    return () => clearInterval(timer);
  }, [app.sid, no, load]);

  const share = async () => {
    const title = `Urban Tandoor · ${bill.bill_no}`;
    try {
      if (navigator.share) {
        await navigator.share({ title, text: bill.text });
        return;
      }
      await navigator.clipboard.writeText(bill.text);
      app.toast("Receipt copy ho gayi. WhatsApp mein paste kar dein.");
    } catch (e) {
      if (e?.name !== "AbortError") window.open(`https://wa.me/?text=${encodeURIComponent(bill.text)}`, "_blank", "noopener");
    }
  };

  const stamp = bill?.status.toLowerCase();
  return (
    <div className="screen">
      <TitleBar title="Bill" back={`/order/${no}`} />
      <main className="scroll">
        {error && !bill && (
          <div className="center">
            <p className="note" role="status" style={{ margin: 0 }}>{error}</p>
            <button className="btn outline" onClick={() => app.go(`/order/${no}`)}>Order dekhein</button>
          </div>
        )}
        {!bill && !error && <div className="center"><div className="spinner" aria-label="Loading" /></div>}
        {bill && (
          <>
            <article className="receipt" aria-label={`Receipt ${bill.bill_no}`}>
              <div className="top">
                <div className="logo" style={{ color: "#fff" }}><Flame /></div>
                <div className="brand-name" style={{ fontSize: 20 }}>{bill.restaurant}</div>
                <div className="muted">{bill.branch} branch</div>
                <div className={`paid-stamp ${stamp}`}>{bill.status === "PAID" ? "Paid" : bill.status_label}</div>
              </div>
              <div className="rule" />
              <div className="meta">
                <span>Bill</span><span>{bill.bill_no}</span>
                <span>Order</span><span>{bill.order_nos.join(", ")}</span>
                <span>Date</span><span>{when(bill.created_at)}</span>
                <span>Naam</span><span>{bill.customer}</span>
                {bill.table_nos && <><span>Table</span><span>{bill.table_nos.join(", ")}</span></>}
              </div>
              <div className="rule" />
              {bill.lines.map((ln, i) => (
                <div className="item" key={i}>
                  <span>
                    {ln.qty} × {ln.item}
                    {(realSize(ln.size) || ln.add_ons.length > 0) && (
                      <small>{[realSize(ln.size), ...ln.add_ons].filter(Boolean).join(" · ")}</small>
                    )}
                    {ln.includes && <small>{ln.includes.join(" + ")}</small>}
                  </span>
                  <span>{rs(ln.line_total_pkr)}</span>
                </div>
              ))}
              <div className="rule" />
              <div className="item"><span>Subtotal</span><span>{rs(bill.subtotal_pkr)}</span></div>
              {bill.discount_pkr > 0 && <div className="item"><span>Discount</span><span>−{rs(bill.discount_pkr)}</span></div>}
              {bill.points_pkr > 0 && <div className="item"><span>Points</span><span>−{rs(bill.points_pkr)}</span></div>}
              {bill.tax && <div className="item"><span>{bill.tax.label} {bill.tax.percent}%</span><span>{rs(bill.tax.amount_pkr)}</span></div>}
              {(bill.charges || []).map((c) => <div className="item" key={c.label}><span>{c.label}{c.percent ? ` ${c.percent}%` : ""}</span><span>{rs(c.amount_pkr)}</span></div>)}
              {bill.delivery_fee_pkr > 0 && <div className="item"><span>Delivery</span><span>{rs(bill.delivery_fee_pkr)}</span></div>}
              <div className="item big"><span>Total</span><span>{rs(bill.total_pkr)}</span></div>
              {bill.payments.length > 0 && <div className="rule" />}
              {bill.payments.map((p, i) => (
                <div className="item" key={i}>
                  <span>
                    Paid · {p.method}
                    {(p.tip_pkr > 0 || p.change_pkr > 0) && (
                      <small>{[p.tip_pkr > 0 && `tip ${rs(p.tip_pkr)}`, p.change_pkr > 0 && `change ${rs(p.change_pkr)}`]
                        .filter(Boolean).join(" · ")}</small>
                    )}
                  </span>
                  <span>{rs(p.amount_pkr)}</span>
                </div>
              ))}
              {bill.balance_pkr > 0 && <div className="item big" style={{ color: "var(--warn)" }}><span>Baqi (due)</span><span>{rs(bill.balance_pkr)}</span></div>}
              {bill.paid_at && <div className="muted" style={{ textAlign: "right", marginTop: 4 }}>Paid {when(bill.paid_at)}</div>}
              <div className="thanks">Shukriya! Phir tashreef layein.</div>
            </article>
            <div className="row no-print">
              <button className="btn outline" onClick={() => window.print()}>Download PDF</button>
              <button className="btn" onClick={share}>Share</button>
            </div>
            <p className="muted no-print" style={{ textAlign: "center", margin: 0 }}>
              Download PDF: print screen pe "Save as PDF" chunein.
            </p>
          </>
        )}
      </main>
    </div>
  );
}
