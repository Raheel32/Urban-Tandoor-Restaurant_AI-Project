// LOG IN or MAKE AN ACCOUNT: phone number + a PIN the customer chooses (4-6 digits). No SMS codes.
import { useEffect, useState } from "react";
import { store } from "../api.js";
import { useApp } from "../state.jsx";
import { Close, Flame } from "../components/Icons.jsx";

export default function Login() {
  const app = useApp();
  // #/login/card/new: from the hub or a friend's link. Start with a new account and go to the stamp card afterwards.
  // From the checkout: back to the checkout. Everybody else goes to the chat, where ordering starts.
  const next = { card: "/account", checkout: "/checkout" }[app.route.param] || "/";
  const [mode, setMode] = useState(app.route.extra === "new" ? "register" : "login");
  const friend = !!store.get("ut_ref");
  const [f, setF] = useState({ phone: "", pin: "", pin2: "", name: "", remember: true, marketing: false });
  const [error, setError] = useState(null);
  const [working, setWorking] = useState(false);
  const set = (k) => (e) => setF({ ...f, [k]: k === "remember" || k === "marketing" ? e.target.checked : k.startsWith("pin") ? e.target.value.replace(/\D/g, "") : e.target.value });
  useEffect(() => { if (app.account) app.swap(next); }, []);   // logged in already  // eslint-disable-line react-hooks/exhaustive-deps
  const [min, max] = app.settings?.pin_digits || [4, 6];

  const submit = async (e) => {
    e.preventDefault();
    setError(null);
    if (mode === "register" && f.pin !== f.pin2) { setError("Dono PIN ek jaise nahi hain."); return; }
    setWorking(true);
    try {
      if (mode === "login") await app.login(f.phone, f.pin, f.remember);
      else await app.register(f.phone, f.name, f.pin, f.remember, f.marketing);
      app.toast(mode === "login" ? "Welcome back!" : "Account ban gaya.");
      app.swap(next);
    } catch (err) {
      setError(err.message);
      setF((old) => ({ ...old, pin: "", pin2: "" }));
    } finally {
      setWorking(false);
    }
  };

  return (
    <div className="screen">
      <header className="header" style={{ borderBottom: "none" }}>
        <button className="icon-btn round" onClick={() => app.swap(next === "/checkout" ? next : "/")} aria-label="Close"><Close /></button>
      </header>
      <main className="scroll" style={{ padding: "8px 24px 24px" }}>
        <div className="logo" style={{ width: 56, height: 56, color: "#fff" }}><Flame size={30} /></div>
        <div className="brand-name" style={{ color: "var(--red)", fontSize: 20 }}>Urban Tandoor</div>
        <div>
          <h1 style={{ margin: 0, fontSize: 28, lineHeight: 1.2, fontWeight: 600 }}>
            {mode === "login" ? "Wapas aaye? Login karein" : "Apna account banayein"}
          </h1>
          <p className="muted" style={{ fontSize: 15, margin: "8px 0 0" }}>
            {next === "/account" ? "Bas naam, number aur PIN. Phir aap ka stamp card tayyar hai." : "Aap ke addresses aur pichle orders yaad rahenge. Login ke baghair bhi order ho sakta hai."}
          </p>
        </div>
        {friend && mode === "register" && <div className="note">Aap ke dost ne bulaya hai. Pehle mukammal order (Rs. {app.settings?.loyalty?.bonus_min_order_pkr || 500} ya zyada) ke baad aap dono ko 1 extra stamp.</div>}
        <div className="segment" role="group" aria-label="Login or new account">
          <button type="button" aria-pressed={mode === "login"} onClick={() => { setMode("login"); setError(null); }}>Login</button>
          <button type="button" aria-pressed={mode === "register"} onClick={() => { setMode("register"); setError(null); }}>Naya account</button>
        </div>
        <form className="stack" onSubmit={submit}>
          {mode === "register" && (
            <label className="field">Naam
              <input className="input" required minLength={2} maxLength={60} autoComplete="name" value={f.name} onChange={set("name")} />
            </label>
          )}
          <label className="field">Phone number
            <input className="input" required type="tel" inputMode="tel" autoComplete="tel" placeholder="0300 1234567"
                   value={f.phone} onChange={set("phone")} />
          </label>
          <label className="field">PIN <span className="hint">{min} se {max} digit</span>
            <input className="input pin" required type="password" inputMode="numeric" maxLength={max} minLength={mode === "register" ? min : 1}
                   autoComplete={mode === "login" ? "current-password" : "new-password"} value={f.pin} onChange={set("pin")} />
          </label>
          {mode === "register" && (
            <label className="field">PIN dobara
              <input className="input pin" required type="password" inputMode="numeric" maxLength={max} autoComplete="new-password"
                     value={f.pin2} onChange={set("pin2")} />
              <span className="hint">1234 ya 1111 jaisa aasaan PIN nahi chalega.</span>
            </label>
          )}
          <label className="check">
            <input type="checkbox" checked={f.remember} onChange={set("remember")} />
            Is phone pe {app.settings?.remember_days || 30} din yaad rakhein
          </label>
          {mode === "register" && (
            <label className="check">
              <input type="checkbox" checked={f.marketing} onChange={set("marketing")} />
              Mujhe offers aur naye deals bhejein (SMS / WhatsApp). Kabhi bhi band kar sakte hain.
            </label>
          )}
          {error && <div className="alert" role="alert">{error}</div>}
          <button className="btn" disabled={working}>{working ? "Ek second…" : mode === "login" ? "Login" : "Account banayein"}</button>
        </form>
        <p className="muted" style={{ textAlign: "center", fontSize: 13 }}>
          PIN bhool gaye? Restaurant ko call karein — staff aap ko naya PIN de dega.
        </p>
      </main>
    </div>
  );
}
