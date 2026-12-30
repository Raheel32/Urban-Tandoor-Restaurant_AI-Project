// The pieces every page shares: header, footer, chat buttons, dish / deal / branch cards, loading messages, icons.
import { useEffect, useState } from "react";
import { APP_URL, WHATSAPP, cleanAddress, mapsLink, pkr, whatsappLink } from "./config.js";
import { brand, footerNav, nav, photos } from "./content.js";
import { imageUrl } from "./api.js";

// ---------------------------------------------------------------- icons (simple line drawings, no icon library)
const Svg = ({ size = 20, children, ...p }) => (
  <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8"
       strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" {...p}>{children}</svg>
);
export const Icon = {
  chat: (p) => <Svg {...p}><path d="M4 5h16v11H9l-5 4z" /></Svg>,
  bag: (p) => <Svg {...p}><path d="M5 8h14l-1 12H6z" /><path d="M9 8a3 3 0 0 1 6 0" /></Svg>,
  table: (p) => <Svg {...p}><rect x="4" y="5" width="16" height="15" rx="2" /><path d="M4 10h16M9 3v4M15 3v4" /></Svg>,
  pin: (p) => <Svg {...p}><path d="M12 21s7-6.2 7-12a7 7 0 0 0-14 0c0 5.8 7 12 7 12z" /><circle cx="12" cy="9" r="2.5" /></Svg>,
  clock: (p) => <Svg {...p}><circle cx="12" cy="12" r="9" /><path d="M12 7v5l3 2" /></Svg>,
  phone: (p) => <Svg {...p}><path d="M5 4h4l2 5-2.5 1.5a11 11 0 0 0 5 5L15 13l5 2v4a2 2 0 0 1-2 2A16 16 0 0 1 3 6a2 2 0 0 1 2-2z" /></Svg>,
  whatsapp: (p) => <Svg {...p}><path d="M4 20l1.3-4A8 8 0 1 1 8 18.7z" /><path d="M9 9.5c0 3 2.5 5.5 5.5 5.5l1-1.5-2-1-1 .8a4 4 0 0 1-2-2l.8-1-1-2z" /></Svg>,
  arrow: (p) => <Svg {...p}><path d="M5 12h14M13 6l6 6-6 6" /></Svg>,
  mic: (p) => <Svg {...p}><rect x="9" y="3" width="6" height="11" rx="3" /><path d="M5 11a7 7 0 0 0 14 0M12 18v3" /></Svg>,
  globe: (p) => <Svg {...p}><circle cx="12" cy="12" r="9" /><path d="M3 12h18M12 3a14 14 0 0 1 0 18M12 3a14 14 0 0 0 0 18" /></Svg>,
  person: (p) => <Svg {...p}><circle cx="12" cy="8" r="4" /><path d="M4 21a8 8 0 0 1 16 0" /></Svg>,
  menu: (p) => <Svg {...p}><path d="M4 7h16M4 12h16M4 17h16" /></Svg>,
  close: (p) => <Svg {...p}><path d="M6 6l12 12M18 6L6 18" /></Svg>,
  leaf: (p) => <Svg size={14} {...p}><path d="M5 19c0-9 6-14 14-14 0 8-5 14-14 14z" /><path d="M5 19l7-7" /></Svg>,
  flame: (p) => <Svg {...p}><path d="M12 3c1 4 6 6 6 11a6 6 0 0 1-12 0c0-3 2-4 2-7 2 1 3 3 3 5 1-2 1-6 1-9z" /></Svg>,
  search: (p) => <Svg {...p}><circle cx="11" cy="11" r="6.5" /><path d="M16 16l4.5 4.5" /></Svg>,
  up: (p) => <Svg {...p}><path d="M12 19V5M6 11l6-6 6 6" /></Svg>,
  bike: (p) => <Svg {...p}><circle cx="5.5" cy="16.5" r="3" /><circle cx="18.5" cy="16.5" r="3" /><path d="M8.5 16.5h7l-2-7h-3M13.5 9.5H17l1.5 4M4 11h5" /></Svg>,
  home: (p) => <Svg {...p}><path d="M4 11l8-7 8 7v9h-5v-6H9v6H4z" /></Svg>,
  headset: (p) => <Svg {...p}><path d="M4 14v-2a8 8 0 0 1 16 0v2" /><rect x="3" y="13" width="4" height="6" rx="1.5" /><rect x="17" y="13" width="4" height="6" rx="1.5" /><path d="M19 19c0 2-2 2.5-5 2.5" /></Svg>,
  check: (p) => <Svg {...p}><path d="M5 12l5 5 9-10" /></Svg>,
};

// A picture for dishes without a photo: the category's drawing on a warm tile.
export function CategoryArt({ category = "", size = 44 }) {
  const n = category.toLowerCase();
  const path = n.includes("bever") ? <><path d="M7 4h10l-1 16H8L7 4z" /><path d="M7 9h10" /></>
    : n.includes("bbq") ? <><path d="M4 11h16v3a6 6 0 0 1-6 6h-4a6 6 0 0 1-6-6v-3z" /><path d="M8 7c0-2 2-2 2-4M13 7c0-2 2-2 2-4" /></>
    : n.includes("fast") ? <><path d="M4 10a8 5 0 0 1 16 0z" /><path d="M4 14h16M5 18h14" /></>
    : n.includes("pizza") ? <><path d="M12 3l9 17H3z" /><circle cx="11" cy="13" r="1" /><circle cx="14" cy="16" r="1" /></>
    : n.includes("dessert") ? <><path d="M5 11h14l-2 9H7z" /><path d="M8 11a4 4 0 0 1 8 0" /></>
    : n.includes("breakfast") ? <><circle cx="12" cy="13" r="7" /><circle cx="12" cy="13" r="2.5" /></>
    : n.includes("chinese") ? <><path d="M3 12h18a9 9 0 0 1-18 0z" /><path d="M14 3l-3 9M19 4l-6 8" /></>
    : <><path d="M3 13h18a9 9 0 0 1-18 0z" /><path d="M8 9c0-2 2-2 2-4M13 9c0-2 2-2 2-4" /></>;
  return <Svg size={size} strokeWidth="1.4">{path}</Svg>;
}

// ---------------------------------------------------------------- the chat bubble (the customer app's widget.js)
// Buttons with data-ut-open open the chat panel at that screen; data-ut-say puts words in the message box (the
// customer still presses send). If the widget can't load, the button is a normal link to the app instead.
function useWidget() {
  useEffect(() => {
    if (document.querySelector("script[data-ut-widget]")) return;
    const s = document.createElement("script");
    s.src = `${APP_URL}/widget.js`;
    s.async = true;
    s.setAttribute("data-ut-widget", "");
    s.setAttribute("data-app", APP_URL);
    s.setAttribute("data-label", "Chat with Urban Tandoor");
    document.body.appendChild(s);
  }, []);
}

export function ChatLink({ path = "/", say = "", className = "btn", children, ...rest }) {
  return (
    <a href={`${APP_URL}/#${path}`} data-ut-open={path} data-ut-say={say || undefined} className={className} {...rest}>
      {children}
    </a>
  );
}

// "+ Add to order": the chat opens with the dish already in the cart (the customer app's #/add/... screen).
export const addPath = (dish, branch) => `/add/${dish.menu_id}${branch ? `/${branch}` : ""}`;

export const OrderButton = ({ className = "btn btn-red", label = "Order online" }) => (
  <ChatLink path="/menu" className={className}><Icon.bag />{label}</ChatLink>
);
export const BookButton = ({ className = "btn btn-ghost", branch }) => (
  <a href={`/locations/${branch ? `?branch=${encodeURIComponent(branch)}` : ""}#book`} className={className}><Icon.table />Book a table</a>
);

// ---------------------------------------------------------------- page frame
const Logo = () => (
  <a className="logo" href="/" aria-label={`${brand.name}, home`}>
    <span className="logo-mark"><Icon.flame size={18} /></span>
    <span className="logo-text">{brand.name}</span>
    <span className="logo-urdu" lang="ur" dir="rtl">{brand.urdu}</span>
  </a>
);

export function Page({ current, children }) {
  useWidget();
  const [open, setOpen] = useState(false);               // the phone's menu, a list that folds out under the header
  useEffect(() => {
    if (!open) return undefined;
    const onKey = (e) => { if (e.key === "Escape") setOpen(false); };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [open]);
  const links = nav.map((n) => <a key={n.href} href={n.href} aria-current={current === n.href ? "page" : undefined}>{n.label}</a>);
  return (
    <>
      <a className="skip" href="#main">Skip to content</a>
      <header className="site-header">
        <div className="wrap header-row">
          <Logo />
          <nav className="main-nav" aria-label="Main">{links}</nav>
          <div className="header-actions">
            <OrderButton className="btn btn-red header-order" />
            <button className="nav-toggle" aria-expanded={open} aria-controls="phone-nav" aria-label={open ? "Close menu" : "Open menu"}
                    onClick={() => setOpen(!open)}>
              {open ? <Icon.close /> : <Icon.menu />}
            </button>
          </div>
        </div>
        <nav id="phone-nav" className="phone-nav" hidden={!open} aria-label="Main, phone">
          <div className="wrap" onClick={(e) => { if (e.target.closest("a")) setOpen(false); }}>{links}</div>
        </nav>
      </header>
      <main id="main">{children}</main>
      <Footer />
    </>
  );
}

function Footer() {
  const wa = whatsappLink();
  return (
    <footer className="site-footer">
      <div className="wrap footer-row">
        <div><Logo /><p>{brand.tagline}</p></div>
        <nav className="footer-links" aria-label="Footer">
          {footerNav.map((n) => <a key={n.href} href={n.href}>{n.label}</a>)}
          {wa && <a href={wa} target="_blank" rel="noopener">WhatsApp</a>}
          <span>© {new Date().getFullYear()} {brand.name}, {brand.city}</span>
        </nav>
      </div>
    </footer>
  );
}

// ---------------------------------------------------------------- headings, bands, loading, errors
export const Eyebrow = ({ children }) => <p className="eyebrow">{children}</p>;

export function PageHero({ eyebrow, title, children }) {
  return (
    <section className="page-hero">
      <div className="wrap">
        <Eyebrow>{eyebrow}</Eyebrow>
        <h1>{title}</h1>
        {children && <div className="page-hero-text">{children}</div>}
      </div>
    </section>
  );
}

// The big mahogany band at the end of a page.
export function Band({ eyebrow, title, text, children }) {
  return (
    <section className="section">
      <div className="wrap">
        <div className="band">
          <div>{eyebrow && <Eyebrow>{eyebrow}</Eyebrow>}<h2 className="h-md">{title}</h2><p>{text}</p></div>
          <div className="hero-actions">{children}</div>
        </div>
      </div>
    </section>
  );
}

export function Loading({ slow, rows = 3, what = "the menu" }) {
  return (
    <div className="loading" role="status" aria-live="polite">
      <div className="skeleton-grid">{Array.from({ length: rows }, (_, i) => <div key={i} className="skeleton" />)}</div>
      <p className="muted">{slow ? "Waking up the kitchen… the first visit can take up to a minute." : `Loading ${what}…`}</p>
    </div>
  );
}

export function LoadError({ retry, what = "this" }) {
  return (
    <div className="load-error" role="alert">
      <p><strong>We couldn't load {what} right now.</strong> Please check your internet and try again.</p>
      <button className="btn btn-ghost-dark" onClick={retry}>Try again</button>
    </div>
  );
}

// ---------------------------------------------------------------- cards
// The API's dish status (chatbot/cards.py): AVAILABLE, LOW ("Only a few left") and NO_RECIPE can be ordered;
// OUT_OF_STOCK ("Sold out") and DISABLED ("Coming soon") can't.
export const ORDERABLE = new Set(["AVAILABLE", "LOW", "NO_RECIPE"]);
export const photoOf = (name) => photos[(name || "").trim().toLowerCase()] || null;

export function DishCard({ dish, category, branch }) {
  const img = (dish.image?.includes("?v=") && imageUrl(dish.image)) || photoOf(dish.name) || imageUrl(dish.image);     // uploaded photo first
  const soldOut = !ORDERABLE.has(dish.status || "AVAILABLE");     // sold out, or "coming soon" (not on sale yet)
  const tags = dish.special || dish.veg || dish.rating || (dish.note && !soldOut);
  return (
    <article className={`dish${soldOut ? " sold-out" : ""}`}>
      <div className={`dish-pic${img ? "" : " art"}`}>
        {img ? <img src={img} alt="" loading="lazy" /> : <CategoryArt category={category} />}
        {soldOut && <span className="pill">{dish.note || "Sold out"}</span>}
      </div>
      <div className="dish-body">
        <div className="dish-title"><h3>{dish.name}</h3><span className="price">{pkr(dish.price_pkr)}</span></div>
        {dish.description && <p className="muted small">{dish.description}</p>}
        {tags && (
          <div className="dish-tags">
            {dish.special && <span className="note">Chef's Special</span>}
            {dish.veg && <span className="veg"><Icon.leaf /> Veg</span>}
            {dish.rating && <span className="dish-stars">★ {dish.rating.average} ({dish.rating.count})</span>}
            {dish.note && !soldOut && <span className="note">{dish.note}</span>}
          </div>
        )}
        {!soldOut && (
          <div className="dish-foot">
            <ChatLink path={addPath(dish, branch)} className="btn btn-soft btn-sm btn-wide" aria-label={`Add ${dish.name} to your order`}>+ Add to order</ChatLink>
          </div>
        )}
      </div>
    </article>
  );
}

// The first dish of the deal that has a photo ("2 x Chicken Biryani" -> chicken biryani).
const dealPhoto = (deal) => [...(deal.includes || []), ...(deal.choices || []).flatMap((c) => c.options.map((o) => o.name))]
  .map((text) => photoOf(text.replace(/^\d+\s*[x×]\s*/i, "").replace(/\s*\(.*\)$/, ""))).find(Boolean);

export function DealCard({ deal, big = false }) {
  const img = dealPhoto(deal);
  const inside = [...(deal.includes || []), ...(deal.choices || []).map((c) => `${c.qty} × ${c.label} (${c.options.map((o) => o.name).join(" / ")})`)].join(", ");
  const Title = big ? "h2" : "h3";
  return (
    <article className={big ? "feature-deal" : "deal"}>
      <div className="deal-pic">{img ? <img src={img} alt="" loading="lazy" /> : <CategoryArt category="bbq" size={64} />}</div>
      <div className="deal-body">
        <div className="deal-tags">
          {deal.saving_pkr > 0 && <span className={`pill ${big ? "copper" : "ok"}`}>Save {pkr(deal.saving_pkr)}</span>}
          {deal.when && <span className="mono muted">{deal.when}</span>}
        </div>
        <Title>{deal.name}</Title>
        {deal.description && <p className="muted small">{deal.description}</p>}
        <p className={`muted${big ? "" : " small"}`}>{inside}</p>
        <div className="deal-foot">
          <span><span className="price">{pkr(deal.price_pkr)}</span>
            {deal.normal_price_pkr > deal.price_pkr && <s className="was">{pkr(deal.normal_price_pkr)}</s>}</span>
          <ChatLink path="/menu/Deals" className={`btn btn-red${big ? "" : " btn-sm"}`} aria-label={`Get the ${deal.name} deal`}>
            {big ? "Get this deal" : "+ Get deal"}</ChatLink>
        </div>
      </div>
    </article>
  );
}

// onPick: on the Branches page the card fills the booking form; elsewhere it links to that page.
export function BranchCard({ branch, phone, onPick, picked = false }) {
  return (
    <article className={`branch${picked ? " picked" : ""}`}>
      <div className="branch-body">
        <div className="branch-head">
          <h3>{branch.name}</h3>
          <span className={`status ${branch.open ? "open" : "closed"}`}>{branch.open ? "Open now" : "Closed now"}</span>
        </div>
        <p className="muted small">{cleanAddress(branch.address)}</p>
        <p className="muted small branch-hours"><span>{branch.hours_text || branch.hours}{!branch.open && branch.status_text ? ` · ${branch.status_text}` : ""}</span>
          <a className="text-link" href={mapsLink(branch.address)} target="_blank" rel="noopener">Directions</a></p>
        <div className="branch-foot">
          {phone && <a className="text-link mono" href={`tel:${phone.replace(/[^\d+]/g, "")}`}>{phone}</a>}
          {onPick ? <button type="button" className="text-link" aria-pressed={picked} onClick={onPick}>{picked ? "Selected for booking" : "Select for booking"}</button>
            : <a className="text-link" href={`/locations/?branch=${encodeURIComponent(branch.id)}#book`}>Book a table</a>}
        </div>
      </div>
    </article>
  );
}

export { WHATSAPP };
