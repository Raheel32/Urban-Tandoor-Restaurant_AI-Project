// The pieces every page shares: header, footer, chat buttons, dish / deal / branch cards, loading messages, icons.
import { useEffect, useState } from "react";
import { APP_URL, WHATSAPP, cleanAddress, mapsLink, pkr, whatsappLink } from "./config.js";
import { brand, nav } from "./content.js";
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

export const OrderButton = ({ className = "btn btn-red", label = "Order online" }) => (
  <ChatLink path="/menu" className={className}><Icon.bag />{label}</ChatLink>
);
export const BookButton = ({ className = "btn btn-ghost", branch }) => (
  <ChatLink path="/" say={`I'd like to book a table${branch ? ` at ${branch}` : ""}`} className={className}>
    <Icon.table />Book a table
  </ChatLink>
);

// ---------------------------------------------------------------- page frame
export function Page({ current, dark = false, children }) {
  useWidget();
  const [open, setOpen] = useState(false);
  useEffect(() => { document.body.classList.toggle("no-scroll", open); }, [open]);
  return (
    <>
      <a className="skip" href="#main">Skip to content</a>
      <header className={`site-header${dark ? " on-dark" : ""}`}>
        <div className="wrap header-row">
          <a className="logo" href="/" aria-label={`${brand.name} home`}>
            <span className="logo-mark"><Icon.flame size={18} /></span>
            <span className="logo-text">Urban <em>Tandoor</em></span>
          </a>
          <nav className={`main-nav${open ? " open" : ""}`} aria-label="Main">
            {nav.map((n) => (
              <a key={n.href} href={n.href} aria-current={current === n.href ? "page" : undefined}>{n.label}</a>
            ))}
            <OrderButton className="btn btn-red nav-order" />
          </nav>
          <button className="nav-toggle" aria-expanded={open} aria-label={open ? "Close menu" : "Open menu"}
                  onClick={() => setOpen(!open)}>
            {open ? <Icon.close /> : <Icon.menu />}
          </button>
        </div>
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
      <div className="wrap footer-grid">
        <div>
          <a className="logo" href="/"><span className="logo-mark"><Icon.flame size={18} /></span>
            <span className="logo-text">Urban <em>Tandoor</em></span></a>
          <p className="muted-light">{brand.tagline}</p>
          <p className="urdu footer-urdu" lang="ur">{brand.urdu}</p>
        </div>
        <div>
          <h3>Visit</h3>
          {nav.slice(1).map((n) => <a key={n.href} href={n.href}>{n.label}</a>)}
        </div>
        <div>
          <h3>Order</h3>
          <ChatLink path="/menu" className="">Order online</ChatLink>
          <ChatLink path="/" say="I'd like to book a table" className="">Book a table</ChatLink>
          <ChatLink path="/account" className="">Track my order</ChatLink>
          {wa && <a href={wa} target="_blank" rel="noopener">WhatsApp</a>}
        </div>
      </div>
      <div className="wrap footer-base">
        <span>© {new Date().getFullYear()} {brand.name}, {brand.city}</span>
        <span>Ordering assistant powered by AI · a real person is one tap away</span>
      </div>
    </footer>
  );
}

// ---------------------------------------------------------------- headings, loading, errors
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
export function DishCard({ dish, category }) {
  const img = imageUrl(dish.image);
  const soldOut = !ORDERABLE.has(dish.status || "AVAILABLE");     // sold out, or "coming soon" (not on sale yet)
  return (
    <article className={`dish${soldOut ? " sold-out" : ""}`}>
      <div className="dish-pic">
        {img ? <img src={img} alt={dish.name} loading="lazy" /> : <CategoryArt category={category} />}
        {soldOut && <span className="tag tag-dark">{dish.note || "Sold out"}</span>}
      </div>
      <div className="dish-body">
        <h3>{dish.name}{dish.veg && <span className="veg" title="Vegetarian"><Icon.leaf /> Veg</span>}</h3>
        {dish.rating && <p className="dish-stars" title={`${dish.rating.average} of 5 from ${dish.rating.count} ratings`}>
          ★ {dish.rating.average} <span>({dish.rating.count})</span></p>}
        {dish.description && <p className="muted small">{dish.description}</p>}
        {dish.note && !soldOut && <p className="small note">{dish.note}</p>}
        <div className="dish-foot">
          <span className="price">{pkr(dish.price_pkr)}</span>
          {!soldOut && <ChatLink path={`/menu/${category}`} className="btn btn-saffron btn-sm"
                                 aria-label={`Order ${dish.name}`}>Order</ChatLink>}
        </div>
      </div>
    </article>
  );
}

export function DealCard({ deal }) {
  return (
    <article className="deal">
      <div className="deal-top">
        {deal.saving_pkr > 0 && <span className="tag tag-saffron">Save {pkr(deal.saving_pkr)}</span>}
        <h3>{deal.name}</h3>
        {deal.description && <p className="muted-light">{deal.description}</p>}
      </div>
      <ul className="deal-list">
        {(deal.includes || []).map((x) => <li key={x}><Icon.check size={16} />{x}</li>)}
        {(deal.choices || []).map((c) => (
          <li key={c.label}><Icon.check size={16} />{c.qty} × {c.label}: {c.options.map((o) => o.name).join(" / ")}</li>
        ))}
      </ul>
      {deal.when && <p className="small deal-when"><Icon.clock size={14} /> {deal.when}</p>}
      <div className="deal-foot">
        <div>
          <span className="price big">{pkr(deal.price_pkr)}</span>
          {deal.normal_price_pkr > deal.price_pkr && <s className="was">{pkr(deal.normal_price_pkr)}</s>}
        </div>
        <ChatLink path="/" say={`I'd like the ${deal.name} deal`} className="btn btn-red btn-sm">Get this deal</ChatLink>
      </div>
    </article>
  );
}

export function BranchCard({ branch, map = false, phone }) {
  return (
    <article className="branch">
      {map && (
        <iframe className="branch-map" title={`Map of ${branch.name}`} loading="lazy"
                src={`https://www.google.com/maps?q=${encodeURIComponent(cleanAddress(branch.address))}&output=embed`} />
      )}
      <div className="branch-body">
        <div className="branch-head">
          <h3>{branch.name}</h3>
          <span className={`status ${branch.open ? "open" : "closed"}`}>{branch.open ? "Open now" : "Closed now"}</span>
        </div>
        <p className="row"><Icon.pin size={18} /><span>{cleanAddress(branch.address)}</span></p>
        <p className="row"><Icon.clock size={18} /><span>{branch.hours_text || branch.hours}
          {!branch.open && branch.status_text ? <><br /><span className="muted small">{branch.status_text}</span></> : null}</span></p>
        {phone && <p className="row"><Icon.phone size={18} /><a href={`tel:${phone.replace(/[^\d+]/g, "")}`}>{phone}</a></p>}
        <div className="branch-actions">
          <a className="btn btn-ghost-dark btn-sm" href={mapsLink(branch.address)} target="_blank" rel="noopener">Directions</a>
          <BookButton className="btn btn-red btn-sm" branch={branch.name} />
        </div>
      </div>
    </article>
  );
}

export { WHATSAPP };
