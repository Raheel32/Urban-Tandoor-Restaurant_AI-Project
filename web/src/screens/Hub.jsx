// THE HUB (#/hub/<code>): the page behind the QR code on the counter (docs/HUB.md). One page, one tap to everything a guest
// wants. Without a code (#/hub) it works too, only the guest Wi-Fi is missing.
import { useEffect, useState } from "react";
import { api, store } from "../api.js";
import { useApp } from "../state.jsx";
import { Bubble, CategoryIcon, Copy, Flame, Go, Insta, Star, WifiOn } from "../components/Icons.jsx";
import { Stamps } from "../components/StampCard.jsx";
import { SpinHint } from "../components/Wheel.jsx";

function Row({ icon, title, sub, onClick, href, open }) {
  const inside = <><span className="hub-ic">{icon}</span><span className="hub-text"><strong>{title}</strong>{sub && <span className="muted">{sub}</span>}</span><Go /></>;
  return href ? <a className="hub-row" href={href} target="_blank" rel="noopener noreferrer">{inside}</a>
    : <button type="button" className="hub-row" onClick={onClick} aria-expanded={open}>{inside}</button>;
}

function WifiBox({ wifi }) {
  const app = useApp();
  const copy = async () => {
    try { await navigator.clipboard.writeText(wifi.password); app.toast("Password copy ho gaya."); } catch { app.toast("Copy nahi hua. Password upar likha hai.", "warn"); }
  };
  return (
    <div className="hub-wifi">
      <div><span className="muted">Network</span><strong>{wifi.name}</strong></div>
      {wifi.password ? (
        <>
          <div><span className="muted">Password</span><strong className="mono">{wifi.password}</strong></div>
          <button type="button" className="btn small" onClick={copy}><Copy /> Password copy karein</button>
        </>
      ) : <span className="muted">Is network ka password nahi hai.</span>}
      <span className="muted">Phone ki Wi-Fi settings mein yeh network chunein.</span>
    </div>
  );
}

export default function Hub() {
  const app = useApp();
  const code = app.route.param;
  const [hub, setHub] = useState(null);
  const [wifi, setWifi] = useState(false);
  useEffect(() => {
    let alive = true;
    api.hub(code).then((h) => alive && setHub(h)).catch(() => alive && setHub({}));       // the links below work without it
    return () => { alive = false; };
  }, [code]);

  // The guest stands at this branch's counter: choose it for them, but never change a cart that has another branch.
  const branch = hub?.branch;
  const start = async (path) => {
    if (branch && !app.cart.branch) await app.setBranch(branch.id);
    app.go(path);
  };
  const rules = app.settings?.loyalty;
  const mine = app.me?.loyalty;
  const bonusOn = rules?.enabled && rules.bonus_every > 0 && rules.bonus_points > 0;

  return (
    <div className="screen">
      <main className="scroll hub">
        <div className="hub-hero">
          <img src="/dishes/mutton-karahi.webp" alt="" />
          <div className="hub-logo"><Flame size={34} /></div>
          <h1>Urban Tandoor</h1>
          <p>{branch?.name ? `Khush aamdeed, ${branch.name}` : "BBQ, biryani aur karahi"}</p>
        </div>

        {bonusOn && (
          <button type="button" className="stamp-card slim" onClick={() => app.go(app.account ? "/card" : "/login/card/new")}>
            <span className="stamp-head"><strong>{mine ? "Mera stamp card" : "Stamp card banayein"}</strong><Go /></span>
            <Stamps have={mine?.stamps || 0} every={rules.bonus_every} />
            <span>{mine ? `${mine.orders_to_bonus} aur, phir Rs. ${rules.bonus_points} ke points. Counter par QR dikhayein.`
              : `Har ${rules.bonus_every} orders par Rs. ${rules.bonus_points} ke points. App download nahi karni.`}</span>
          </button>
        )}
        <SpinHint />

        <nav className="hub-list" aria-label="Urban Tandoor">
          <Row icon={<Bubble />} title="AI chat se order karein" sub="Likhein ya bolein, AI order bana de ga" onClick={() => start("/")} />
          <Row icon={<CategoryIcon name="Pakistani" />} title="Menu aur order" sub="Dekhein, order karein, track karein" onClick={() => start("/menu")} />
          {app.settings?.reservations_enabled && <Row icon={<CategoryIcon name="Book table" />} title="Table book karein" onClick={() => start("/book")} />}
          {hub?.wifi && <Row icon={<WifiOn />} title="Free Wi-Fi" sub={hub.wifi.name} open={wifi} onClick={() => setWifi(!wifi)} />}
          {hub?.wifi && wifi && <WifiBox wifi={hub.wifi} />}
          <Row icon={<Bubble />} title="Suggestion box" sub="Naam likhne ki zaroorat nahi" onClick={() => app.go(`/suggest${branch ? `/${code}` : ""}`)} />
          {hub?.google_review && <Row icon={<Star />} title="Google par review likhein" href={hub.google_review} />}
          {hub?.instagram && <Row icon={<Insta />} title="Instagram" href={hub.instagram} />}
        </nav>
      </main>
    </div>
  );
}

// "#/r/<code>": a friend's link. Keep the code until an account is made, then forget it.
export function FriendLink() {
  const app = useApp();
  const code = app.route.param;
  useEffect(() => {
    if (app.account) { app.toast("Aap ka account pehle se hai. Yeh link naye dost ke liye hai."); window.location.replace("#/card"); return; }
    if (/^[A-Za-z0-9]{6}$/.test(code || "")) store.set("ut_ref", code.toUpperCase());
    window.location.replace("#/login/card/new");
  }, []); // eslint-disable-line react-hooks/exhaustive-deps
  return <div className="center"><div className="spinner" aria-label="Loading" /></div>;
}
