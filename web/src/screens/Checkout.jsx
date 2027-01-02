// CHECKOUT in two steps, exactly like the chat:
//   1. the form -> "Review order": the restaurant's rules check everything and show a summary. NOTHING is sent yet.
//   2. the summary -> "Haan, place karo": now the order is sent. (Changing the cart in between needs a new review.)
// No AI is used on this screen.
import { useEffect, useState } from "react";
import { api, rs, store } from "../api.js";
import { useApp } from "../state.jsx";
import { TitleBar } from "../components/ui.jsx";

const TYPE_LABEL = { delivery: "Delivery", pickup: "Pickup", dine_in: "Dine-in" };
const PAY_LABEL = { cash: "Cash", card: "Card", online: "Online transfer" };

export default function Checkout() {
  const app = useApp();
  const me = app.me;
  const types = (app.settings?.order_types || ["delivery", "pickup"]).filter((t) => TYPE_LABEL[t]);
  const payments = Object.keys(PAY_LABEL).filter((p) => (app.settings?.payment_choices || ["cash"]).includes(p));
  const saved = me?.addresses || [];
  const zones = app.areas?.enabled ? app.areas.areas : [];          // delivery areas (empty = any address, fee by phone)
  const zoneOf = (ref) => zones.find((z) => z.zone_id === ref || z.area === ref);
  // The QR code of a table was scanned: dine-in at that table. The PIN is asked once (docs/QR_TABLES.md).
  const atTable = app.table && app.table.branch.id === app.cart.branch?.id && types.includes("dine_in") ? app.table : null;
  const [f, setF] = useState({
    order_type: atTable ? "dine_in" : types.includes("delivery") ? "delivery" : types[0], name: "", phone: "",
    address_id: saved[0]?.id || "new", address: "", landmark: "", delivery_instructions: "",
    area: zoneOf(saved[0]?.area)?.zone_id || "",
    when: "asap", time: "", table_no: atTable?.table_no || "", table_pin: "", payment: payments[0] || "cash", note: "",
  });
  const set = (k) => (e) => setF({ ...f, [k]: e?.target ? e.target.value : e });
  useEffect(() => {                                     // addresses arrive after login
    if (saved.length && f.address_id === "new" && !f.address) {
      setF((old) => ({ ...old, address_id: saved[0].id, area: old.area || zoneOf(saved[0].area)?.zone_id || "" }));
    }
  }, [saved.length]);                                   // eslint-disable-line react-hooks/exhaustive-deps
  const pickAddress = (a) => setF({ ...f, address_id: a.id, area: zoneOf(a.area)?.zone_id || f.area });

  useEffect(() => {                                     // open / closed changes during the day: check again here
    api.branches().then((branches) => app.patch({ branches })).catch(() => {});
  }, []);                                               // eslint-disable-line react-hooks/exhaustive-deps
  const branchNow = app.branches.find((b) => b.id === app.cart.branch?.id);
  const closed = branchNow && branchNow.open === false;
  const [review, setReview] = useState(null);           // step 2 when set
  const [error, setError] = useState(null);
  const [working, setWorking] = useState(false);
  const [pin, setPin] = useState({ want: false, value: "", remember: true });
  const [keep, setKeep] = useState(false);                                       // "no, keep my points"
  const [code, setCode] = useState({ open: false, value: "", error: null });     // promo code (docs/PROMO_CODES.md)
  const [offers, setOffers] = useState(false);       // "Send me offers": never ticked for the customer (docs/MARKETING.md)

  if (!app.cart.lines.length && !review) {
    return (
      <div className="screen">
        <TitleBar title="Checkout" />
        <div className="center">
          <p className="muted">Cart khali hai. Pehle kuch add karein.</p>
          <button className="btn outline" onClick={() => app.go("/menu")}>Menu dekhein</button>
        </div>
      </div>
    );
  }

  const delivery = f.order_type === "delivery";
  const dineIn = f.order_type === "dine_in";
  const needsPin = !(atTable?.verified && Number(f.table_no) === atTable.table_no);
  const zone = delivery ? zoneOf(f.area) : null;
  const otherBranch = zone && app.cart.branch && zone.branch_id !== app.cart.branch.id;
  const subtotal = app.cart.subtotal_pkr;
  const zoneFee = zone && (zone.free_above_pkr != null && subtotal >= zone.free_above_pkr ? 0 : zone.fee_pkr);
  const moveCart = async () => {
    const data = await app.setBranch(zone.branch_id, true);
    if (data) app.refreshMenu(zone.branch_id);
  };
  const details = () => {
    const d = { order_type: f.order_type, payment: f.payment, note: f.note || null };
    if (!me && dineIn) d.name = f.name.trim() || `Table ${f.table_no} guest`;
    else if (!me) { d.name = f.name; d.phone = f.phone; }
    if (delivery) {
      if (f.address_id !== "new") d.address_id = f.address_id;
      else d.address = f.address;
      d.landmark = f.landmark || null;
      d.delivery_instructions = f.delivery_instructions || null;
      if (f.area) d.area = f.area;
    }
    if (f.order_type === "pickup") d.pickup_time = f.when === "asap" ? "asap" : f.time;
    if (dineIn) {
      d.table_no = f.table_no ? Number(f.table_no) : null;
      if (needsPin) d.table_pin = f.table_pin;
    }
    return d;
  };

  const doReview = async (e) => {
    e.preventDefault();
    setError(null);
    setWorking(true);
    try {
      const data = await api.review(app.sid, details());
      app.applyView(data);
      setReview(data);
      window.scrollTo(0, 0);
    } catch (err) {
      setError(err.message);
    } finally {
      setWorking(false);
    }
  };

  const place = async () => {
    setError(null);
    setWorking(true);
    try {
      const data = await api.place(app.sid, review.token, !me && pin.want ? pin.value : null, pin.remember, offers);
      app.applyView(data);
      app.refreshMenu(app.cart.branch?.id);          // stock went down
      if (data.login?.token) {
        store.set("ut_token", data.login.token);
        store.set("ut_ref", null);
        await app.loadMe();
        app.toast("Account ban gaya. Agli baar sirf phone aur PIN.");
      } else if (data.login?.error) {
        app.toast(data.login.error, "warn");
      }
      app.startChat(app.sid).catch(() => {});        // the chat shows the receipt too
      app.go(`/order/${data.order.order_no}`);
    } catch (err) {
      setError(err.message);
      if (err.status === 409) setReview(null);        // summary expired or the cart changed: review again
    } finally {
      setWorking(false);
    }
  };

  const usePoints = async (on) => {                     // the same order, checked again: a new summary with the new total
    setError(null);
    setWorking(true);
    try {
      const data = await api.usePoints(app.sid, on);
      app.applyView(data);
      setReview(data);
    } catch (err) {
      setError(err.message);
      if (err.status === 409) setReview(null);
    } finally {
      setWorking(false);
    }
  };

  const useCode = async (value) => {
    setCode({ ...code, error: null });
    setWorking(true);
    try {
      const data = await api.useCode(app.sid, value);
      app.applyView(data);
      setReview(data);
      setCode({ open: false, value: "", error: null });
    } catch (err) {
      setCode({ ...code, error: err.message });           // the summary they saw still counts
    } finally {
      setWorking(false);
    }
  };

  // ---------------------------------------------------------------- step 2: the summary
  if (review) {
    const r = review.review;
    const points = r.points;                           // only for a logged-in customer (docs/LOYALTY.md)
    const pinOk = !pin.want || /^\d{4,6}$/.test(pin.value);
    return (
      <div className="screen">
        <TitleBar title="Order check karein" />
        <main className="scroll">
          <section className="box warm stack" aria-label="Order summary" style={{ gap: 4 }}>
            <div className="label">{r.order_type} · {r.branch}</div>
            {r.items.map((line) => <div className="line-sum" key={line}><span>{line.split(" = ")[0]}</span><span>{rs(line.split(" = ")[1]?.replace(/[^0-9.]/g, ""))}</span></div>)}
            {r.delivery_fee_pkr ? <div className="line-sum muted"><span>Delivery{r.delivery_area ? ` · ${r.delivery_area}` : ""}</span><span>{rs(r.delivery_fee_pkr)}</span></div> : null}
            {r.delivery_fee_pkr === 0 && <div className="line-sum muted"><span>Delivery{r.delivery_area ? ` · ${r.delivery_area}` : ""}</span><span>Free</span></div>}
            {r.promo && <div className="line-sum" style={{ color: "var(--red)" }}><span>🏷️ Code {r.promo.code}</span><span>−{rs(r.promo.discount_pkr)}</span></div>}
            {points?.used > 0 && <div className="line-sum" style={{ color: "var(--red)" }}><span>🎁 Points</span><span>−{rs(points.used)}</span></div>}
            <div className="divider" />
            <div className="line-sum" style={{ fontWeight: 600, fontSize: 16 }}><span>Total</span><span>{rs(r.total_pkr)}</span></div>
            <div className="muted">{r.table_no ? `Table ${r.table_no} · ` : ""}{r.name}{r.phone ? ` · ${r.phone}` : ""}{r.payment ? ` · ${r.payment}` : ""}</div>
            {r.delivery_address && <div className="muted">📍 {r.delivery_address}{r.landmark && r.landmark !== "none" ? ` (near ${r.landmark.replace(/^near\s+/i, "")})` : ""}</div>}
            {r.rider_instructions && r.rider_instructions !== "none" && <div className="muted">🛵 {r.rider_instructions}</div>}
            {r.pickup_time && <div className="muted">⏰ Ready by {r.pickup_time}</div>}
            {r.delivery_minutes ? <div className="muted">🛵 Delivery andaazan {r.delivery_minutes} minute (khana tayyar hone ke baad)</div>
              : r.estimated_minutes && <div className="muted">Andaazan {r.estimated_minutes} minute</div>}
          </section>
          {points && (points.used > 0 || points.can_use > 0) && (       // asked before placing (docs/LOYALTY.md)
            <section className="box stack ask-points" aria-label="Points" style={{ gap: 10 }}>
              <div><strong>{points.used > 0 ? `${points.used} points lag gaye: ${rs(points.used)} ki bachat` : `🎁 Is order mein points use karein? ${rs(points.can_use)} ki bachat`}</strong><br />
                <span className="muted">Aap ke paas {points.balance.toLocaleString("en-PK")} points hain.</span></div>
              <div className="two">
                <button type="button" className={`btn${points.used > 0 ? "" : " outline"}`} aria-pressed={points.used > 0} disabled={working || points.used > 0} onClick={() => usePoints(true)}>{points.used > 0 ? "Points lage hain" : "Haan, use karein"}</button>
                <button type="button" className="btn ghost" aria-pressed={keep && !points.used} disabled={working} onClick={() => { setKeep(true); if (points.used) usePoints(false); }}>{points.used > 0 ? "Hata dein" : keep ? "Theek hai, baad mein" : "Nahi, baad mein"}</button>
              </div>
            </section>
          )}
          {r.promo ? (
            <button type="button" className="btn ghost" disabled={working} onClick={() => useCode("")}>Code {r.promo.code} hata dein</button>
          ) : code.open ? (
            <form className="box stack" onSubmit={(e) => { e.preventDefault(); useCode(code.value.trim()); }}>
              <label className="field">Promo code
                <input className="input" autoFocus autoCapitalize="characters" autoComplete="off" maxLength={30} value={code.value}
                       onChange={(e) => setCode({ ...code, value: e.target.value.toUpperCase(), error: null })} />
              </label>
              {code.error && <div className="alert" role="alert">{code.error}</div>}
              <button className="btn outline" disabled={working || code.value.trim().length < 3}>Code lagayein</button>
            </form>
          ) : <button type="button" className="btn ghost" onClick={() => setCode({ ...code, open: true })}>🏷️ Promo code hai?</button>}
          {points?.will_earn > 0 && <p className="muted" style={{ margin: 0 }}>🎁 Is order se {points.will_earn} points milenge.</p>}
          {!me && r.phone && app.settings?.loyalty?.enabled && (
            <p className="muted" style={{ margin: 0 }}>🎁 Account wale customers ko har order pe points milte hain. Neeche PIN bana lein.</p>
          )}
          {(r.charges_note || []).map((n) => <p className="muted" key={n} style={{ margin: 0 }}>{n}</p>)}
          {r.phone_check && <div className="note">📞 Order ke baad restaurant is number pe call karke confirm karega, phir khana banega.</div>}
          {r.transfer && <div className="note">💳 Online transfer: order ke baad account details milengi. Transfer check hone ke baad hi khana niklega.</div>}

          {!me && r.phone && (
            <section className="box stack">
              <label className="check">
                <input type="checkbox" checked={pin.want} onChange={(e) => setPin({ ...pin, want: e.target.checked })} />
                Agli baar ke liye PIN bana lein (address aur orders yaad rahenge)
              </label>
              {pin.want && (
                <>
                  <label className="field">PIN ({app.settings?.pin_digits?.join("-") || "4-6"} digit)
                    <input className="input pin" type="password" inputMode="numeric" autoComplete="new-password" maxLength={6}
                           value={pin.value} onChange={(e) => setPin({ ...pin, value: e.target.value.replace(/\D/g, "") })} />
                  </label>
                  <label className="check">
                    <input type="checkbox" checked={pin.remember} onChange={(e) => setPin({ ...pin, remember: e.target.checked })} />
                    Is phone pe {app.settings?.remember_days || 30} din yaad rakhein
                  </label>
                </>
              )}
            </section>
          )}
          {r.phone && !(me && me.marketing?.ok) && (
            <label className="check">
              <input type="checkbox" checked={offers} onChange={(e) => setOffers(e.target.checked)} />
              Mujhe offers aur naye deals bhejein (SMS / WhatsApp). Kabhi bhi band kar sakte hain.
            </label>
          )}
          {error && <div className="alert" role="alert">{error}</div>}
          <button className="btn" onClick={place} disabled={working || !pinOk}>
            {working ? "Bhej rahe hain…" : `Haan, place karo · ${rs(r.total_pkr)}`}
          </button>
          <button className="btn ghost" onClick={() => setReview(null)} disabled={working}>Kuch change karna hai</button>
        </main>
      </div>
    );
  }

  // ---------------------------------------------------------------- step 1: the form
  return (
    <div className="screen">
      <TitleBar title="Checkout" right={<span className="muted" style={{ fontWeight: 600 }}>{app.cart.items_count} items</span>} />
      <form className="scroll" onSubmit={doReview}>
        {types.length > 1 && (
          <div className="segment" role="group" aria-label="Order type">
            {types.map((t) => (
              <button type="button" key={t} aria-pressed={f.order_type === t} onClick={() => set("order_type")(t)}>{TYPE_LABEL[t]}</button>
            ))}
          </div>
        )}

        {!me && (
          <div className="stack">
            <label className="field">{dineIn ? "Naam (optional)" : "Naam"}
              <input className="input" required={!dineIn} minLength={2} maxLength={60} autoComplete="name" value={f.name} onChange={set("name")} />
            </label>
            {!dineIn && <label className="field">Mobile number
              <input className="input" required type="tel" inputMode="tel" autoComplete="tel" placeholder="0300 1234567"
                     value={f.phone} onChange={set("phone")} />
            </label>}
            <p className="muted" style={{ margin: 0 }}>Pehle bhi order kiya hai? <a href="#/login/checkout">Login karein</a></p>
          </div>
        )}

        {delivery && (
          <section className="stack" aria-labelledby="addr-h" style={{ gap: 8 }}>
            <h2 id="addr-h" className="label">Address</h2>
            {saved.map((a) => (
              <button type="button" key={a.id} className="choice" aria-pressed={f.address_id === a.id} onClick={() => pickAddress(a)}>
                <span className="radio" />
                <span><strong>{a.label || "Saved"}</strong> · {a.address}</span>
              </button>
            ))}
            {saved.length > 0 && (
              <button type="button" className="choice" aria-pressed={f.address_id === "new"} onClick={() => set("address_id")("new")}>
                <span className="radio" /><span><strong>Naya address</strong></span>
              </button>
            )}
            {f.address_id === "new" && (
              <label className="field">
                <span className={saved.length ? "sr-only" : ""}>Delivery address</span>
                <textarea className="textarea" required minLength={10} maxLength={250} autoComplete="street-address"
                          placeholder="House/flat, street, block, area" value={f.address} onChange={set("address")} />
              </label>
            )}
            {zones.length > 0 && (
              <div className="stack" style={{ gap: 6 }}>
                <label className="field">Area
                  <select className="input" required value={f.area} onChange={set("area")}>
                    <option value="" disabled>Apna area chunein</option>
                    {[...new Set(zones.map((z) => z.branch_name))].map((b) => (
                      <optgroup key={b} label={`${b} branch se`}>
                        {zones.filter((z) => z.branch_name === b).map((z) => (
                          <option key={z.zone_id} value={z.zone_id} disabled={!z.active}>
                            {z.area}{z.active ? "" : " (abhi band)"}
                          </option>
                        ))}
                      </optgroup>
                    ))}
                  </select>
                  <span className="hint">Aap ka area list mein nahi? Phir pickup chunein ya restaurant ko call karein.</span>
                </label>
                {zone && !otherBranch && (
                  <div className="muted" aria-live="polite">
                    🛵 {zoneFee === 0 ? "Free delivery" : `Delivery ${rs(zoneFee)}`} · takreeban {zone.eta_minutes} minute
                    {zone.min_order_pkr > subtotal && <><br /><strong>Kam az kam order {rs(zone.min_order_pkr)}: {rs(zone.min_order_pkr - subtotal)} aur add karein.</strong></>}
                    {zoneFee > 0 && zone.free_above_pkr != null && <><br />{rs(zone.free_above_pkr - subtotal)} aur ka order karein, delivery free.</>}
                  </div>
                )}
                {otherBranch && (
                  <div className="note" role="status">
                    {zone.area} mein delivery hamari <strong>{zone.branch_name}</strong> branch se hoti hai. Aap ka cart
                    {" "}{app.cart.branch.name} ka hai.
                    <button type="button" className="btn outline" style={{ marginTop: 8 }} onClick={moveCart} disabled={app.busy}>
                      Cart {zone.branch_name} branch pe le jayein
                    </button>
                  </div>
                )}
              </div>
            )}
            <div className="row">
              <label className="field">Landmark <span className="hint">(optional)</span>
                <input className="input" maxLength={120} placeholder="near Agha's" value={f.landmark} onChange={set("landmark")} />
              </label>
              <label className="field">Rider ke liye <span className="hint">(optional)</span>
                <input className="input" maxLength={200} placeholder="gate pe call karein" value={f.delivery_instructions} onChange={set("delivery_instructions")} />
              </label>
            </div>
          </section>
        )}

        {f.order_type === "pickup" && (
          <section className="stack" style={{ gap: 8 }}>
            <h2 className="label">Kab lenge?</h2>
            <div className="chips">
              <button type="button" className="chip" aria-pressed={f.when === "asap"} onClick={() => set("when")("asap")}>Jaldi se jaldi</button>
              <button type="button" className="chip" aria-pressed={f.when === "later"} onClick={() => set("when")("later")}>Baad mein</button>
            </div>
            {f.when === "later" && (
              <label className="field">Time
                <input className="input" type="time" required value={f.time} onChange={set("time")} />
                <span className="hint">Kam az kam {app.settings?.pickup_min_lead_minutes || 20} minute baad</span>
              </label>
            )}
          </section>
        )}

        {dineIn && (
          <section className="stack" style={{ gap: 8 }}>
            {atTable ? <div className="note"><strong>{atTable.label}</strong> · {atTable.branch.name}. Khana isi table par aaye ga.</div> : (
              <label className="field">Table number
                <input className="input" type="number" min={1} max={500} required value={f.table_no} onChange={set("table_no")} />
              </label>
            )}
            {needsPin && (
              <label className="field">Table PIN
                <input className="input pin" inputMode="numeric" autoComplete="off" required minLength={4} maxLength={4} pattern="[0-9]{4}"
                       value={f.table_pin} onChange={(e) => setF({ ...f, table_pin: e.target.value.replace(/\D/g, "") })} />
                <span className="hint">4 digit ka PIN waiter se poochein. Sirf ek baar likhna hai.</span>
              </label>
            )}
          </section>
        )}

        {!dineIn && <section>
          <h2 className="label">Payment</h2>
          <div className="chips" role="group" aria-label="Payment">
            {payments.map((p) => (
              <button type="button" key={p} className="chip" aria-pressed={f.payment === p} onClick={() => set("payment")(p)}>{PAY_LABEL[p]}</button>
            ))}
          </div>
        </section>}

        <label className="field">Kitchen ke liye note <span className="hint">(optional)</span>
          <input className="input" maxLength={200} placeholder="kam mirch" value={f.note} onChange={set("note")} />
        </label>

        <section className="box warm" aria-label="Cart">
          {app.cart.lines.map((ln) => (
            <div className="line-sum" key={ln.line_id}><span>{ln.qty} × {ln.item}{ln.includes ? ` (${ln.includes.join(" + ")})` : ""}</span><span>{rs(ln.line_total_pkr)}</span></div>
          ))}
          <div className="divider" />
          <div className="line-sum" style={{ fontWeight: 600 }}><span>Subtotal</span><span>{rs(app.cart.subtotal_pkr)}</span></div>
        </section>

        {closed && (
          <div className="alert" role="alert">
            {branchNow.name}: {branchNow.status_text}. Abhi order nahi ho sakta.
            {app.branches.filter((b) => b.open && b.id !== branchNow.id).map((b) => ` ${b.name} khula hai.`)}
          </div>
        )}
        {error && <div className="alert" role="alert">{error}</div>}
        <button className="btn" disabled={working || otherBranch || closed}>{working ? "Check ho raha hai…" : "Order check karein"}</button>
        <p className="muted" style={{ textAlign: "center", margin: 0 }}>Agle step mein summary dikhegi. Abhi kuch nahi bheja jayega.</p>
      </form>
    </div>
  );
}
