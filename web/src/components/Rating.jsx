// "KHANA KAISA LAGA?": stars for the food and the service, then (optional) every dish and a comment. docs/RATINGS.md
//   <RatingForm>      the form, on the order screen
//   <RatingQuestion>  the card in the chat and on the welcome screen, 30 minutes after an order is completed
import { useEffect, useState } from "react";
import { api, store } from "../api.js";
import { useApp } from "../state.jsx";

const WORDS = ["", "Bohat kharab", "Kharab", "Theek", "Achha", "Zabardast"];

// Five stars as radio buttons, so the keyboard and screen readers work too.
export function Stars({ label, name, value, onChange, small }) {
  return (
    <fieldset className={`stars${small ? " small" : ""}`}>
      <legend>{label}</legend>
      <div className="stars-row">
        {[1, 2, 3, 4, 5].map((n) => (
          <label key={n} className={n <= (value || 0) ? "on" : ""}>
            <input type="radio" name={name} value={n} checked={value === n} onChange={() => onChange(n)} />
            <span aria-hidden="true">★</span><span className="sr">{n} star{n > 1 ? "s" : ""}, {WORDS[n]}</span>
          </label>
        ))}
        {!small && <span className="stars-word" aria-hidden="true">{WORDS[value || 0]}</span>}
      </div>
    </fieldset>
  );
}

// The average next to a dish on the menu (only sent once enough customers rated it).
export function DishStars({ rating }) {
  if (!rating) return null;
  return <div className="dish-stars" title={`${rating.average} of 5 from ${rating.count} ratings`}>★ {rating.average} <span>({rating.count})</span></div>;
}

export function RatingForm({ order, onSaved, onLater }) {
  const app = useApp();
  const r = order.rating;
  const [food, setFood] = useState(r?.food || 0);
  const [service, setService] = useState(r?.service || 0);
  const [dishes, setDishes] = useState(r?.dishes || {});
  const [comment, setComment] = useState(r?.comment || "");
  const [each, setEach] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState(null);
  if (!r) return null;
  const complete = r.food && r.service;                       // on WhatsApp somebody may have rated the food only
  if (complete || !r.can_rate) {
    if (!r.rated) return null;
    return (
      <div className="note" role="status">
        <strong>Aap ki rating</strong><br />Khana {"★".repeat(r.food)}{r.service ? <> · Service {"★".repeat(r.service)}</> : null}
        <br />{r.low ? "Maazrat ke sab theek nahi tha. Hamari team isay dekh rahi hai." : "Shukriya! Aap ki rating se hum behtar hote hain."}
      </div>
    );
  }
  const low = [food, service, ...Object.values(dishes)].some((n) => n > 0 && n <= r.low_stars);
  const send = async (e) => {
    e.preventDefault();
    setSaving(true); setError(null);
    try {
      const saved = await api.rate(app.sid, order.order_no, {
        food, service, comment: comment.trim() || null,
        dishes: Object.entries(dishes).map(([menu_id, stars]) => ({ menu_id, stars })),
      });
      app.toast("Shukriya! Rating mil gayi.");
      onSaved(saved);
    } catch (err) {
      setError(err.message);
      setSaving(false);
    }
  };
  return (
    <form className="rating-form" onSubmit={send} aria-label="Rate your order">
      <strong className="rating-title">Khana kaisa laga?</strong>
      <div className="muted">{order.order_no} · {order.items.slice(0, 2).join(", ")}{order.items.length > 2 ? "…" : ""}</div>
      <Stars label="Khana" name={`food-${order.order_no}`} value={food} onChange={setFood} />
      <Stars label={order.type === "Delivery" ? "Delivery / service" : "Service"} name={`service-${order.order_no}`} value={service} onChange={setService} />
      {(food > 0 || service > 0) && (
        <>
          {!each && <button type="button" className="link-btn" onClick={() => setEach(true)}>Har dish ko alag rate karein (optional)</button>}
          {each && r.rateable.map((d) => (
            <Stars key={d.menu_id} small label={d.name} name={`${d.menu_id}-${order.order_no}`} value={dishes[d.menu_id]}
                   onChange={(n) => setDishes({ ...dishes, [d.menu_id]: n })} />
          ))}
          <label className="field">{low ? "Maazrat! Kya masla hua? Hamari team dekhegi." : "Kuch kehna chahenge? (optional)"}
            <textarea className="input" rows={2} maxLength={300} value={comment} onChange={(e) => setComment(e.target.value)} />
          </label>
        </>
      )}
      {error && <div className="alert" role="alert">{error}</div>}
      <div className="row">
        {onLater && <button type="button" className="btn outline" onClick={onLater}>Baad mein</button>}
        <button className="btn" disabled={saving || !food || !service}>{saving ? "Bhej rahe hain…" : "Rating bhejein"}</button>
      </div>
    </form>
  );
}

// Asks the API once a minute (while the app is open) whether a finished order is waiting for a rating.
export function RatingQuestion() {
  const app = useApp();
  const [order, setOrder] = useState(null);
  const mayHaveOrders = app.orders.length > 0 || !!app.account;
  useEffect(() => {
    if (!app.sid || !mayHaveOrders || order) return undefined;
    let alive = true;
    const ask = () => {
      if (document.visibilityState !== "visible") return;
      api.ratingQuestion(app.sid).then(({ order: o }) => {
        if (alive && o && store.get("ut_rating_later") !== o.order_no) setOrder(o);
      }).catch(() => {});                                      // never disturbs the chat
    };
    ask();
    const timer = setInterval(ask, 60000);
    return () => { alive = false; clearInterval(timer); };
  }, [app.sid, mayHaveOrders, order]);
  if (!order) return null;
  return <RatingForm key={order.order_no} order={order} onSaved={(saved) => { setOrder(saved); app.loadMe(); }}
                     onLater={() => { store.set("ut_rating_later", order.order_no); setOrder(null); }} />;
}
