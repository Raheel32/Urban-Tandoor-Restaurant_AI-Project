// MENU: every dish with its price, live from the API, for ONE branch (prices and stock belong to a branch).
// "+ Add to order" opens the chat with the dish already in the cart.
import { useEffect, useMemo, useState } from "react";
import { mount } from "../start.jsx";
import { api, useData } from "../api.js";
import { Band, ChatLink, DishCard, Eyebrow, Icon, LoadError, Loading, ORDERABLE, Page } from "../ui.jsx";

const saved = () => { try { return localStorage.getItem("ut_branch") || ""; } catch { return ""; } };

function Menu() {
  const branches = useData(() => api.branches());
  const [branch, setBranch] = useState(saved);        // the branch you looked at last time
  useEffect(() => {                                   // first visit: the first open branch
    const list = branches.data;
    if (list?.length && !list.some((b) => b.id === branch)) setBranch((list.find((b) => b.open) || list[0]).id);
  }, [branches.data, branch]);
  const pick = (id) => { setBranch(id); try { localStorage.setItem("ut_branch", id); } catch { /* private mode */ } };

  const { data, error, slow, retry } = useData(() => (branch ? api.menu(branch) : new Promise(() => {})), [branch]);
  const [query, setQuery] = useState("");
  const [category, setCategory] = useState("");       // "" = all dishes
  const [veg, setVeg] = useState(false);
  const [later, setLater] = useState(false);          // show the "Coming soon" dishes too

  const all = useMemo(() => (data ? data.sections.flatMap((s) => s.items.map((dish) => ({ dish, category: s.category }))) : []), [data]);
  const onSale = all.filter((p) => later || p.dish.status !== "DISABLED");
  const comingSoon = all.length - all.filter((p) => p.dish.status !== "DISABLED").length;
  const categories = [...new Set(onSale.map((p) => p.category))];
  const words = query.trim().toLowerCase();
  const shown = onSale.filter(({ dish, category: c }) => (words ? `${dish.name} ${dish.description || ""}`.toLowerCase().includes(words)
    : !category || c === category) && (!veg || dish.veg))                          // searching looks through every category
    .sort((a, b) => ORDERABLE.has(b.dish.status) - ORDERABLE.has(a.dish.status));   // what you can order first
  const here = (branches.data || []).find((b) => b.id === branch);

  return (
    <Page current="/menu/">
      <section className="page-hero" style={{ paddingBottom: 0 }}>
        <div className="wrap menu-hero">
          <div>
            <Eyebrow>Live kitchen stock</Eyebrow>
            <h1>Menu &amp; dishes</h1>
            <p className="muted">Biryani, karahi, BBQ, fast food and more. Tap any dish to add it to your order.</p>
          </div>
          {branches.data && (
            <div>
              <p className="seg-label" id="seg">Prices and stock for</p>
              <div className="segment" role="group" aria-labelledby="seg">
                {branches.data.map((b) => <button key={b.id} type="button" aria-pressed={b.id === branch} onClick={() => pick(b.id)}>{b.name}</button>)}
              </div>
            </div>
          )}
        </div>
      </section>
      <div className="menu-bar">
        <div className="wrap menu-tools">
          <div className="cat-chips" role="group" aria-label="Categories">
            {data && ["", ...categories].map((c) => (
              <button key={c || "all"} type="button" className="chip" aria-pressed={!words && category === c}
                      onClick={() => { setCategory(c); setQuery(""); }}>{c || "All dishes"}</button>
            ))}
          </div>
          <label className="search">
            <span className="sr-only">Search the menu</span><Icon.search />
            <input type="search" placeholder="Search biryani, karahi, shake…" value={query} onChange={(e) => setQuery(e.target.value)} />
          </label>
        </div>
      </div>
      <div className="menu-list">
        <div className="wrap">
          {(error || branches.error) && <LoadError retry={() => { branches.retry(); retry(); }} what="the menu" />}
          {!error && !branches.error && !data && <Loading slow={slow || branches.slow} rows={8} />}
          {data && (comingSoon > 0 || all.some((p) => p.dish.veg)) && (
            <div className="checks">
              {all.some((p) => p.dish.veg) && <label className="check"><input type="checkbox" checked={veg} onChange={(e) => setVeg(e.target.checked)} /> Veg only</label>}
              {comingSoon > 0 && (
                <label className="check"><input type="checkbox" checked={later} onChange={(e) => setLater(e.target.checked)} /> Coming soon ({comingSoon})</label>
              )}
            </div>
          )}
          {data && !shown.length && <p className="empty">No dishes match{words ? ` “${query.trim()}”` : ""}{veg ? " (veg only)" : ""}. Try another word or category.</p>}
          <div className="dish-grid">{shown.map((p) => <DishCard key={p.dish.menu_id} {...p} branch={branch} />)}</div>
        </div>
      </div>
      <Band eyebrow={here ? `${here.name} branch · ${here.open ? "taking orders now" : here.status_text || "closed now"}` : null} title="Your order waits in the chat"
            text="Dishes you add stay in your cart. Review them there, or type what you want in English or Roman Urdu.">
        <ChatLink path="/menu" className="btn btn-saffron">Review in chat</ChatLink>
      </Band>
    </Page>
  );
}

mount(Menu);
