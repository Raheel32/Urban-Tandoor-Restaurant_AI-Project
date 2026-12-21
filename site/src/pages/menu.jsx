// MENU: every dish with its price, by category, live from the API. Pick a branch to see its prices and what's
// sold out right now. "Order" opens the chat at that category, where the + buttons add to the cart.
import { useEffect, useMemo, useState } from "react";
import { mount } from "../start.jsx";
import { api, useData } from "../api.js";
import { DishCard, LoadError, Loading, ORDERABLE, Page, PageHero } from "../ui.jsx";

const slug = (s) => s.toLowerCase().replace(/[^a-z0-9]+/g, "-");

function Menu() {
  const branches = useData(() => api.branches());
  const [branch, setBranch] = useState("");
  const { data, error, slow, retry } = useData(() => api.menu(branch), [branch]);
  const [query, setQuery] = useState("");
  const [veg, setVeg] = useState(false);
  const [later, setLater] = useState(false);          // show the "Coming soon" dishes too
  const [active, setActive] = useState("");

  const sections = useMemo(() => {
    if (!data) return [];
    const q = query.trim().toLowerCase();
    return data.sections
      .map((s) => ({ ...s, items: s.items
        .filter((d) => (!veg || d.veg) && (later || d.status !== "DISABLED") &&
          (!q || d.name.toLowerCase().includes(q) || (d.description || "").toLowerCase().includes(q)))
        .sort((a, b) => ORDERABLE.has(b.status) - ORDERABLE.has(a.status)) }))     // what you can order first
      .filter((s) => s.items.length);
  }, [data, query, veg, later]);
  const comingSoon = data ? data.sections.reduce((n, s) => n + s.items.filter((d) => d.status === "DISABLED").length, 0) : 0;

  // Highlight the category you're looking at in the sticky bar.
  useEffect(() => {
    if (!sections.length) return undefined;
    const seen = new IntersectionObserver((entries) => {
      entries.forEach((e) => { if (e.isIntersecting) setActive(e.target.id); });
    }, { rootMargin: "-140px 0px -60% 0px" });
    sections.forEach((s) => { const el = document.getElementById(slug(s.category)); if (el) seen.observe(el); });
    return () => seen.disconnect();
  }, [sections]);

  const count = sections.reduce((n, s) => n + s.items.length, 0);
  return (
    <Page current="/menu/">
      <PageHero eyebrow="Menu" title="Everything we cook">
        <p>Prices in rupees. Pick your branch to see its prices and what's available right now.</p>
      </PageHero>
      <div className="menu-bar">
        <div className="wrap">
          <div className="menu-tools">
            <label className="field">
              <span className="sr-only">Branch</span>
              <select value={branch} onChange={(e) => setBranch(e.target.value)}>
                <option value="">All branches</option>
                {(branches.data || []).map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}
              </select>
            </label>
            <label className="field grow">
              <span className="sr-only">Search the menu</span>
              <input type="search" placeholder="Search: biryani, tikka, shake…" value={query} onChange={(e) => setQuery(e.target.value)} />
            </label>
            <label className="check"><input type="checkbox" checked={veg} onChange={(e) => setVeg(e.target.checked)} /> Veg only</label>
            {comingSoon > 0 && (
              <label className="check"><input type="checkbox" checked={later} onChange={(e) => setLater(e.target.checked)} />
                Coming soon ({comingSoon})</label>
            )}
          </div>
          {sections.length > 0 && (
            <nav className="cat-chips" aria-label="Menu categories">
              {sections.map((s) => (
                <a key={s.category} href={`#${slug(s.category)}`} className={active === slug(s.category) ? "on" : ""}>
                  {s.category} <span>{s.items.length}</span>
                </a>
              ))}
            </nav>
          )}
        </div>
      </div>
      <div className="wrap section-tight">
        {error && <LoadError retry={retry} what="the menu" />}
        {!error && !data && <Loading slow={slow} rows={6} />}
        {data && !count && <p className="empty">No dishes match “{query}”{veg ? " (veg only)" : ""}. Try another word.</p>}
        {sections.map((s) => (
          <section key={s.category} id={slug(s.category)} className="menu-section">
            <div className="menu-section-head">
              <h2>{s.category}</h2>
              {s.description && <p className="muted">{s.description}</p>}
            </div>
            <div className="dish-grid">{s.items.map((d) => <DishCard key={d.menu_id} dish={d} category={s.category} />)}</div>
          </section>
        ))}
      </div>
    </Page>
  );
}

mount(Menu);
