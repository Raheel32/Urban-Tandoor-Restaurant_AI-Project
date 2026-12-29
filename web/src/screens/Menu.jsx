// The picture menu: search, category pills, a 2-column grid with Add / - n +. Prices and stock are the branch's own.
import { useEffect, useMemo, useState } from "react";
import { DishStars } from "../components/Rating.jsx";
import { api, rs } from "../api.js";
import { useApp } from "../state.jsx";
import { AddOrStep, CartBar, Marks, Thumb, TitleBar } from "../components/ui.jsx";

const soon = (i) => i.status === "DISABLED" || i.status === "NOT_HERE";      // sold out or switched off: a card with its note

export default function Menu() {
  const app = useApp();
  const branchId = app.cart.branch?.id || null;
  const [menu, setMenu] = useState(null);
  const [error, setError] = useState(null);
  const [query, setQuery] = useState("");
  const [category, setCategory] = useState(app.route.param);

  useEffect(() => {
    let alive = true;
    setError(null);
    app.menuFor(branchId).then((m) => alive && setMenu(m)).catch((e) => alive && setError(e.message));
    return () => { alive = false; };
  }, [branchId, app.menuFor]);       // eslint-disable-line react-hooks/exhaustive-deps

  const [deals, setDeals] = useState([]);                       // approved deals (app/deals.py)
  useEffect(() => {
    let alive = true;
    api.deals(branchId).then((d) => alive && setDeals(d)).catch(() => alive && setDeals([]));
    return () => { alive = false; };
  }, [branchId]);
  const sections = menu?.sections || [];
  const pending = !!menu && !error && (menu.branch || null) !== branchId;   // still showing the previous branch's menu
  const dealsOn = deals.length > 0;
  const current = category === "Deals" && dealsOn ? "Deals"
    : category && sections.some((s) => s.category === category) ? category : dealsOn ? "Deals" : sections[0]?.category;
  const [only, setOnly] = useState("");                         // "special" or "veg": one label, through the whole menu
  const has = (mark) => sections.some((s) => s.items.some((i) => i[mark] && !soon(i)));
  const words = query.trim().toLowerCase();
  const shown = useMemo(() => {
    if (words) {                                              // searching looks through the whole menu
      return sections.flatMap((s) => s.items).filter((i) =>
        `${i.name} ${i.description || ""}`.toLowerCase().includes(words) && (!only || i[only]));
    }
    if (only) return sections.flatMap((s) => s.items).filter((i) => i[only]);
    return sections.find((s) => s.category === current)?.items || [];
  }, [sections, current, words, only]);
  const ready = shown.filter((i) => !soon(i));
  const later = shown.filter(soon);

  return (
    <div className="screen">
      <TitleBar title={`Menu${app.cart.branch ? ` · ${app.cart.branch.name}` : ""}`} />
      <main className="scroll">
        {!branchId && (
          <div className="note">
            <strong>Pehle branch chunein</strong> - har branch ki apni qeemat aur stock hai.
            <div className="chips" style={{ marginTop: 10 }}>
              {app.branches.map((b) => (
                <button key={b.id} className="chip" onClick={() => app.setBranch(b.id)} disabled={app.busy}
                      title={b.status_text}>{b.name}{b.open === false ? " · band" : ""}</button>
              ))}
            </div>
          </div>
        )}
        <label className="sr-only" htmlFor="search">Search the menu</label>
        <input id="search" className="search" type="search" placeholder="Biryani, karahi, shake…" value={query}
               onChange={(e) => setQuery(e.target.value)} />
        {(only || has("special") || has("veg")) && (
          <div className="chips" role="group" aria-label="Filter">
            {[["special", "⭐ Chef's Special"], ["veg", "🌿 Sirf veg"]].filter(([k]) => only === k || has(k)).map(([k, label]) => (
              <button key={k} type="button" className={`chip${only === k ? " on" : ""}`} aria-pressed={only === k} onClick={() => setOnly(only === k ? "" : k)}>{label}</button>
            ))}
          </div>
        )}
        {!words && !only && (
          <div className="pills" role="tablist" aria-label="Categories">
            {dealsOn && (
              <button role="tab" aria-selected={current === "Deals"} className={`pill${current === "Deals" ? " on" : ""}`}
                      onClick={() => setCategory("Deals")}>🔥 Deals</button>
            )}
            {sections.map((s) => (
              <button key={s.category} role="tab" aria-selected={s.category === current}
                      className={`pill${s.category === current ? " on" : ""}`} onClick={() => setCategory(s.category)}>
                {s.category}
              </button>
            ))}
          </div>
        )}
        {error && <div className="alert" role="alert">{error}</div>}
        {!menu && !error && <div className="center"><div className="spinner" aria-label="Loading" /></div>}
        {!words && !only && current === "Deals" && (
          <div className="stack">
            {deals.map((d) => <DealCard key={d.deal_id} deal={d} branchId={branchId} />)}
          </div>
        )}
        {menu && ready.length === 0 && (only || current !== "Deals") && <p className="muted">{words ? "Is naam ka koi dish nahi mila." : "Is category mein abhi kuch nahi."}</p>}
        <div className="grid">
          {ready.map((item) => (
            <article className="dish-card" key={item.menu_id}>
              <Thumb src={item.image} alt={item.name} className="photo" />
              <div className="body">
                <div className="dish-name">{item.name}</div>
                <Marks item={item} />
                <DishStars rating={item.rating} />
                {item.note && <div className="muted" style={{ fontSize: 12 }}>{item.note}</div>}
                <div className="price-row">
                  <span className="price">{rs(item.price_pkr)}</span>
                  <AddOrStep item={item} small pill pending={pending} />
                </div>
              </div>
            </article>
          ))}
        </div>
        {later.length > 0 && (
          <div className="soon"><strong>Coming soon:</strong> {later.map((i) => i.name).join(" · ")}</div>
        )}
      </main>
      <CartBar bottom />
    </div>
  );
}


// One deal: what is inside, the price against the dishes on their own, and its choices (e.g. which drink) before Add.
function DealCard({ deal, branchId }) {
  const app = useApp();
  const [picks, setPicks] = useState(deal.choices.map((c) => c.options[0]?.menu_id || ""));
  const inCart = app.cart.lines.filter((l) => l.deal_id === deal.deal_id).reduce((n, l) => n + l.qty, 0);
  return (
    <article className="deal-card" aria-label={deal.name}>
      <div className="deal-top">
        <div>
          <div className="dish-name">{deal.name}</div>
          {deal.description && <div className="muted">{deal.description}</div>}
        </div>
        {deal.saving_pkr > 0 && <span className="deal-save">{rs(deal.saving_pkr)} bachat</span>}
      </div>
      <div className="deal-includes">{deal.includes.join(" + ")}{deal.choices.map((c) => ` + ${c.qty} ${c.label}`).join("")}</div>
      {deal.choices.map((c, n) => (
        <label className="field" key={c.label}>{c.label} chunein
          <select className="input" value={picks[n]} onChange={(e) => setPicks(picks.map((p, k) => (k === n ? e.target.value : p)))}>
            {c.options.map((o) => <option key={o.menu_id} value={o.menu_id}>{o.name}</option>)}
          </select>
        </label>
      ))}
      {deal.when && <div className="muted" style={{ fontSize: 13 }}>⏰ {deal.when}</div>}
      <div className="price-row">
        <span>
          <span className="price">{rs(deal.price_pkr)}</span>
          {deal.normal_price_pkr > deal.price_pkr && <s className="muted" style={{ marginLeft: 8 }}>{rs(deal.normal_price_pkr)}</s>}
        </span>
        {deal.can_order && branchId ? (
          <button className="pill-add" onClick={() => app.addDeal(deal.deal_id, picks)} disabled={app.busy}
                  aria-label={`Add ${deal.name}`}>{inCart ? `Add · ${inCart} cart mein` : "Add"}</button>
        ) : (
          <span className="muted" style={{ fontSize: 13 }}>{branchId ? deal.note : "Pehle branch chunein"}</span>
        )}
      </div>
    </article>
  );
}
