// The frame around every screen: picks the screen from the address (#/menu ...), shows the cart drawer and messages.
import { useEffect, useRef, useState } from "react";
import { AppProvider, embedded, useApp } from "./state.jsx";
import { Toast } from "./components/ui.jsx";
import { Flame, Wifi } from "./components/Icons.jsx";
import Home from "./screens/Home.jsx";
import Menu from "./screens/Menu.jsx";
import CartSheet from "./screens/CartSheet.jsx";
import Checkout from "./screens/Checkout.jsx";
import Tracking from "./screens/Tracking.jsx";
import Login from "./screens/Login.jsx";
import Account from "./screens/Account.jsx";
import Receipt from "./screens/Receipt.jsx";
import Book from "./screens/Book.jsx";
import Table, { ScanTable } from "./screens/Table.jsx";
import Hub, { FriendLink } from "./screens/Hub.jsx";
import Card from "./screens/Card.jsx";
import Suggest from "./screens/Suggest.jsx";

const SCREENS = { home: Home, menu: Menu, checkout: Checkout, order: Tracking, receipt: Receipt, login: Login,
                  account: Account, add: AddFromSite, table: Table, t: ScanTable, book: Book,
                  hub: Hub, r: FriendLink, card: Card, suggest: Suggest };

// "+ Add to order" on the website opens the app here: add the dish once, then show the dish's category
// with the cart bar.
// Without a branch the menu asks for one first. replace(): the back button must not add the dish again.
function AddFromSite() {
  const app = useApp();
  const done = useRef(false);
  useEffect(() => {
    if (done.current) return;
    done.current = true;
    const { param: dish, extra: branch } = app.route;
    app.addFromSite(dish, branch)
      .then(() => app.menuFor(app.cart.branch?.id || branch))
      .then((menu) => menu.sections.find((s) => s.items.some((i) => i.menu_id === dish))?.category)
      .catch(() => null)
      .then((category) => window.location.replace(`#/menu${category ? `/${encodeURIComponent(category)}` : ""}`));
  }, []); // eslint-disable-line react-hooks/exhaustive-deps
  return <div className="center"><div className="spinner" aria-label="Loading" /></div>;
}

function Frame() {
  const app = useApp();
  const online = useOnline();
  const closed = app.cart.branch && app.branches.find((b) => b.id === app.cart.branch.id)?.open === false;

  let body;
  if (app.fatal) {
    body = (
      <div className="center">
        <div className="logo" style={{ width: 56, height: 56, color: "#fff" }}><Flame size={30} /></div>
        <h1 style={{ margin: 0, fontSize: 22 }}>App shuru nahi ho saki</h1>
        <p className="muted" style={{ margin: 0 }}>{app.fatal}</p>
        <button className="btn" style={{ maxWidth: 260 }} onClick={app.init}>Dobara koshish karein</button>
      </div>
    );
  } else if (!app.ready) {
    body = <div className="center"><div className="spinner" aria-label="Loading" /><span className="muted">Urban Tandoor…</span></div>;
  } else {
    const Screen = SCREENS[app.route.name] || Home;
    body = <Screen key={app.route.name + (app.route.param || "")} />;
  }

  return (
    <div className={`app${embedded ? " embedded" : ""}`}>
      {!online && <div className="banner offline" role="status"><Wifi /> Internet nahi hai. Connection aate hi dobara chalega.</div>}
      {closed && <div className="banner" role="status">{app.cart.branch.name} branch abhi orders nahi le rahi. Menu dekh sakte hain.</div>}
      {app.ready && app.table && ["home", "menu", "order"].includes(app.route.name) && (
        <button className="banner table-bar" onClick={() => app.go("/table")}>
          <span>{app.table.label} · {app.table.branch.name}</span><span>{app.table.verified ? "Bill, waiter" : "PIN lagayein"} ›</span>
        </button>
      )}
      {body}
      {app.cartOpen && app.ready && <CartSheet />}
      <Toast />
    </div>
  );
}

function useOnline() {
  const [online, setOnline] = useState(navigator.onLine);
  useEffect(() => {
    const on = () => setOnline(true);
    const off = () => setOnline(false);
    window.addEventListener("online", on);
    window.addEventListener("offline", off);
    return () => { window.removeEventListener("online", on); window.removeEventListener("offline", off); };
  }, []);
  return online;
}

export default function App() {
  return <AppProvider><Frame /></AppProvider>;
}
