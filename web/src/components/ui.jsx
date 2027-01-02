// Pieces used on several screens: the header, the - / + stepper, dish pictures, quick replies, the cart bar, the toast.
import { photoOf } from "../photos.js";
import { useState } from "react";
import { imageUrl, rs } from "../api.js";
import { embedded, useApp } from "../state.jsx";
import { Back, Bag, Bubble, Close, Down, Flame, Person, Plate } from "./Icons.jsx";

// "Regular / Standard" is the only size of most dishes: not worth showing. "Half" or "Large" is.
export const realSize = (size) => (size && !/^(regular|standard)\b/i.test(size) ? size : "");

// Tell the website around the widget to close it (only when the app runs inside the widget).
export const closeWidget = () => window.parent?.postMessage({ type: "urban-tandoor:close" }, "*");

export function Header() {
  const app = useApp();
  const { cart, branches, account, me } = app;
  const name = me?.name || account?.name;
  const branch = cart.branch;
  const open = branches.find((b) => b.id === branch?.id)?.open !== false;
  return (
    <header className="header">
      <button className="logo" onClick={() => app.go("/")} aria-label="Urban Tandoor home" style={{ color: "#fff" }}>
        <Flame />
      </button>
      <div className="brand">
        <div className="brand-name">Urban Tandoor</div>
        {/* An invisible <select> sits on top of the label: tapping it opens the phone's own branch list. */}
        <label className="branch-pick">
          {branch ? (
            open ? <span className="online"><span className="dot" />Online · {branch.name}</span> : <>Band hai · {branch.name}</>
          ) : "Branch chunein"}
          <Down />
          <select aria-label="Choose a branch" value={branch?.id || ""} onChange={(e) => e.target.value && app.setBranch(e.target.value)}>
            <option value="" disabled>Branch chunein</option>
            {branches.map((b) => <option key={b.id} value={b.id}>{b.name}{b.open === false ? " (abhi band)" : ""}</option>)}
          </select>
        </label>
      </div>
      <button className="icon-btn" onClick={() => app.patch({ cartOpen: true })}
              aria-label={`Open cart, ${cart.items_count} items`}>
        <Bag size={21} />
        {cart.items_count > 0 && <span className="badge">{cart.items_count}</span>}
      </button>
      <button className="avatar" onClick={() => app.go(name ? "/account" : "/login")} aria-label={name ? "My account" : "Log in"}>
        {name ? name.trim()[0].toUpperCase() : <Person />}
      </button>
      {embedded && <button className="icon-btn round" onClick={closeWidget} aria-label="Close chat"><Close /></button>}
    </header>
  );
}

// A simple header for the inner screens: back arrow + title.
// `to`: the arrow always goes there (the chat), not to the page before, which may be the login or a page outside the app.
export function TitleBar({ title, back = "/", to, right }) {
  const app = useApp();
  return (
    <header className="header title-bar">
      <button className="icon-btn round" onClick={() => (to ? app.go(to) : window.history.length > 1 ? window.history.back() : app.go(back))} aria-label="Back">
        <Back />
      </button>
      <h1>{title}</h1>
      {right}
    </header>
  );
}

// Always at the bottom of the stamp card and the account: the way to the chat and the menu.
export function OrderBar() {
  const app = useApp();
  return (
    <nav className="order-bar" aria-label="Order">
      <button type="button" className="btn" onClick={() => app.go("/")}><Bubble /> AI chat se order</button>
      <button type="button" className="btn outline" onClick={() => app.go("/menu")}>Menu</button>
    </nav>
  );
}

export function Thumb({ src, alt = "", small, className = "thumb" }) {
  const [failed, setFailed] = useState(false);
  // A photo uploaded in the dashboard (its link has ?v=) first, then our built-in one (photos.js), then the generated picture.
  const url = (src?.includes("?v=") && imageUrl(src)) || photoOf(alt) || imageUrl(src);
  if (!url || failed) return <div className={`${className}${small ? " sm" : ""}`} aria-hidden="true"><Plate /></div>;
  return <img className={`${className}${small ? " sm" : ""}`} src={url} alt={alt} loading="lazy" onError={() => setFailed(true)} />;
}

// The - n + control. `onLess` / `onMore` are the actions; while the cart is busy the buttons wait.
export function Stepper({ qty, name, onLess, onMore, small }) {
  const { busy } = useApp();
  return (
    <span className={`stepper${small ? " small" : ""}`}>
      <button className="minus" onClick={onLess} disabled={busy} aria-label={`One less ${name}`}>−</button>
      <span className="n" aria-live="polite">{qty}</span>
      <button className="plus" onClick={onMore} disabled={busy} aria-label={`One more ${name}`}>+</button>
    </span>
  );
}

// "+" when the dish is not in the cart yet, the stepper when it is.
// pending = the menu of the chosen branch is still loading (the dishes shown are from the menu without a branch): dots, not
// "Abhi nahi", which would look as if the restaurant had stopped serving.
export function AddOrStep({ item, small, pill, pending }) {
  const app = useApp();
  const qty = app.qtyOf(item.menu_id);
  if (pending) return <span className="wait-dots" role="status" aria-label="Load ho raha hai"><i /><i /><i /></span>;
  if (!item.can_add) return <span className="muted">{app.cart.branch ? "Abhi nahi" : ""}</span>;
  if (qty > 0) {
    return <Stepper qty={qty} name={item.name} small={small} onLess={() => app.less(item.menu_id)} onMore={() => app.add(item.menu_id)} />;
  }
  return pill
    ? <button className="pill-add" disabled={app.busy} onClick={() => app.add(item.menu_id)} aria-label={`Add ${item.name}`}>Add</button>
    : <button className="add-btn" disabled={app.busy} onClick={() => app.add(item.menu_id)} aria-label={`Add ${item.name}`}>+</button>;
}

export function QuickReplies({ replies }) {
  const app = useApp();
  if (!replies?.length) return null;
  return (
    <div className="quick" role="group" aria-label="Quick replies">
      {replies.map((q, i) => (
        <button key={`${q.label}-${i}`} className={i === 0 ? "primary" : ""} onClick={() => app.quick(q)} disabled={app.sending}>
          {q.label}
        </button>
      ))}
    </div>
  );
}

export function CartBar({ bottom }) {
  const app = useApp();
  if (!app.cart.items_count) return null;
  return (
    <button className={`cart-bar${bottom ? " bottom" : ""}`} onClick={() => app.patch({ cartOpen: true })}>
      <span>Cart dekhein · {app.cart.items_count} {app.cart.items_count === 1 ? "item" : "items"}</span>
      <span>{rs(app.cart.subtotal_pkr)}</span>
    </button>
  );
}

export function Toast() {
  const { toastMessage: msg } = useApp();
  if (!msg) return null;
  return <div className={`toast ${msg.kind}`} role="status" aria-live="polite">{msg.text}</div>;
}

// The labels staff give a dish (dashboard -> Menu). "Veg" only when somebody checked the recipe, never a guess.
export function Marks({ item }) {
  if (!item.special && !item.veg) return null;
  return (
    <div className="marks">
      {item.special && <span className="mark special">⭐ Chef's Special</span>}
      {item.veg && <span className="mark veg">Veg</span>}
    </div>
  );
}
