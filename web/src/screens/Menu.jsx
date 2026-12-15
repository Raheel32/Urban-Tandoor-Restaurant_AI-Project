// The picture menu: search, category pills, a 2-column grid with Add / - n +. Prices and stock are the branch's own.
import { useEffect, useMemo, useState } from "react";
import { rs } from "../api.js";
import { useApp } from "../state.jsx";
import { AddOrStep, CartBar, Thumb, TitleBar } from "../components/ui.jsx";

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

  const sections = menu?.sections || [];
  const current = category && sections.some((s) => s.category === category) ? category : sections[0]?.category;
  const words = query.trim().toLowerCase();
  const shown = useMemo(() => {
    if (words) {                                              // searching looks through the whole menu
      return sections.flatMap((s) => s.items).filter((i) =>
        `${i.name} ${i.description || ""}`.toLowerCase().includes(words));
    }
    return sections.find((s) => s.category === current)?.items || [];
  }, [sections, current, words]);
  const ready = shown.filter((i) => i.status === "AVAILABLE");
  const later = shown.filter((i) => i.status !== "AVAILABLE");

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
        {!words && (
          <div className="pills" role="tablist" aria-label="Categories">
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
        {menu && ready.length === 0 && <p className="muted">{words ? "Is naam ka koi dish nahi mila." : "Is category mein abhi kuch nahi."}</p>}
        <div className="grid">
          {ready.map((item) => (
            <article className="dish-card" key={item.menu_id}>
              <Thumb src={item.image} alt={item.name} className="photo" />
              <div className="body">
                <div className="dish-name">{item.name}</div>
                {item.note && <div className="muted" style={{ fontSize: 12 }}>{item.note}</div>}
                <div className="price-row">
                  <span className="price">{rs(item.price_pkr)}</span>
                  <AddOrStep item={item} small pill />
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
