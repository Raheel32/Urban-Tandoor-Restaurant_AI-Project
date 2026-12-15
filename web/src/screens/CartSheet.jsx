// The cart drawer: slides up over any screen. - / + change a line, the bin removes it.
import { useEffect } from "react";
import { rs } from "../api.js";
import { useApp } from "../state.jsx";
import { realSize, Stepper, Thumb } from "../components/ui.jsx";
import { Close, Trash } from "../components/Icons.jsx";

export default function CartSheet() {
  const app = useApp();
  const { cart, suggestions } = app;
  const close = () => app.patch({ cartOpen: false });
  useEffect(() => {                                    // Escape closes it (keyboard users)
    const onKey = (e) => e.key === "Escape" && close();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });
  const offer = suggestions.upsell;
  const fee = app.settings?.delivery_fee_pkr;
  const freeAbove = app.areas?.enabled ? app.settings?.delivery_free_above_pkr : null;   // only with delivery areas
  const forFree = freeAbove ? Math.max(0, freeAbove - cart.subtotal_pkr) : null;
  return (
    <div className="backdrop" onClick={(e) => e.target === e.currentTarget && close()}>
      <section className="sheet" role="dialog" aria-modal="true" aria-labelledby="cart-title">
        <div className="grabber"><span /></div>
        <div className="sheet-head">
          <h2 id="cart-title">Aap ka order</h2>
          <button className="icon-btn round" onClick={close} aria-label="Close cart"><Close /></button>
        </div>
        <div className="muted" style={{ padding: "0 16px" }}>
          {cart.branch ? `${cart.branch.name} branch` : "Branch nahi chuni"} · {cart.items_count} {cart.items_count === 1 ? "item" : "items"}
        </div>

        <div className="sheet-body">
          {cart.lines.length === 0 && (
            <div className="center" style={{ padding: 24 }}>
              <p className="muted" style={{ margin: 0 }}>Cart abhi khali hai.</p>
              <button className="btn outline" onClick={() => { close(); app.go("/menu"); }}>Menu dekhein</button>
            </div>
          )}
          {cart.lines.map((ln) => (
            <div className="card-row" key={ln.line_id} style={{ padding: "12px 0" }}>
              <Thumb src={ln.image} alt={ln.item} small />
              <div style={{ flex: 1, minWidth: 0 }}>
                <div className="dish-name">{ln.item}</div>
                {ln.includes && <div className="muted" style={{ fontSize: 13 }}>{ln.includes.join(" + ")}</div>}
                <div className="muted">
                  {[realSize(ln.size), ...(ln.add_ons || [])].filter(Boolean).join(" · ")}
                  {realSize(ln.size) || ln.add_ons?.length ? " · " : ""}
                  {ln.qty > 1 ? `${rs(ln.unit_price_pkr)} each · ${rs(ln.line_total_pkr)}` : rs(ln.line_total_pkr)}
                </div>
              </div>
              {ln.qty === 1 ? (
                <span className="stepper">
                  <button className="minus" onClick={() => app.setQty(ln.line_id, 0)} disabled={app.busy} aria-label={`Remove ${ln.item}`}><Trash /></button>
                  <span className="n">1</span>
                  <button className="plus" onClick={() => app.setQty(ln.line_id, 2)} disabled={app.busy} aria-label={`One more ${ln.item}`}>+</button>
                </span>
              ) : (
                <Stepper qty={ln.qty} name={ln.item} onLess={() => app.setQty(ln.line_id, ln.qty - 1)}
                         onMore={() => app.setQty(ln.line_id, ln.qty + 1)} />
              )}
            </div>
          ))}
          {suggestions.deal_hint && cart.lines.length > 0 && (
            <div className="upsell" style={{ marginTop: 14 }}>
              <div className="text"><strong>{suggestions.deal_hint.text}</strong><br />
                <span className="muted">{suggestions.deal_hint.name} · {rs(suggestions.deal_hint.price_pkr)}</span></div>
              <button className="pill-add" onClick={() => app.switchDeal(suggestions.deal_hint.deal_id)} disabled={app.busy}>Switch</button>
            </div>
          )}
          {offer && cart.lines.length > 0 && (
            <div className="upsell" style={{ marginTop: 14 }}>
              <div className="text"><strong>{offer.text}</strong><br /><span className="muted">{offer.name} · {rs(offer.price_pkr)}</span></div>
              <button className="add-btn" onClick={() => app.add(offer.menu_id)} disabled={app.busy} aria-label={`Add ${offer.name}`}>+</button>
            </div>
          )}
          {cart.lines.length > 0 && (
            <button className="link-btn" onClick={() => app.clearCart()} disabled={app.busy}>Cart khali karein</button>
          )}
        </div>

        {cart.lines.length > 0 && (
          <div className="sheet-foot">
            <div className="sum"><span>Subtotal</span><span>{rs(cart.subtotal_pkr)}</span></div>
            <div className="sum"><span>Delivery</span><span>{forFree === 0 ? "Free" : fee ? `${rs(fee)} (sirf delivery)` : "Area ke hisaab se"}</span></div>
            {forFree > 0 && <div className="muted" style={{ fontSize: 13 }}>{rs(forFree)} aur ka order karein, delivery free.</div>}
            <div className="sum total"><span>Total</span><span>{rs(cart.subtotal_pkr)}</span></div>
            <button className="btn" onClick={() => { close(); app.go("/checkout"); }}>Checkout</button>
            <div className="muted" style={{ textAlign: "center", fontSize: 12 }}>
              Qeemat aur stock order bhejne se pehle dobara check hote hain.
            </div>
          </div>
        )}
      </section>
    </div>
  );
}
