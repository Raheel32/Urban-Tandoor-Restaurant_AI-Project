// AT THE TABLE (docs/QR_TABLES.md). The QR code on a table opens #/t/CODE: the app learns the branch and the table.
// The guest types the PIN from the waiter once; then this page shows everything ordered at the table, "call the waiter"
// and "ask for the bill". It asks the API again every 15 seconds, so orders from the other phones at the table show too.
import { useEffect, useRef, useState } from "react";
import { api, rs } from "../api.js";
import { useApp } from "../state.jsx";
import { CartBar, Header } from "../components/ui.jsx";

export function ScanTable() {
  const app = useApp();
  const done = useRef(false);
  const [error, setError] = useState(null);
  useEffect(() => {
    if (done.current) return;
    done.current = true;
    api.scanTable(app.sid, app.route.param)
      .then((data) => { app.applyView(data); if (data.message) app.toast(data.message, "warn"); window.location.replace("#/table"); })
      .catch((e) => setError(e.message));
  }, []); // eslint-disable-line react-hooks/exhaustive-deps
  if (!error) return <div className="center"><div className="spinner" aria-label="Loading" /></div>;
  return (
    <div className="center">
      <p className="alert" role="alert">{error}</p>
      <button className="btn outline" style={{ maxWidth: 260 }} onClick={() => app.go("/menu")}>Menu dekhein</button>
    </div>
  );
}

export function PinForm({ onDone }) {
  const app = useApp();
  const [pin, setPin] = useState("");
  const [error, setError] = useState(null);
  const [working, setWorking] = useState(false);
  const send = async (e) => {
    e.preventDefault();
    setWorking(true);
    setError(null);
    try {
      app.applyView(await api.tablePin(app.sid, pin));
      onDone?.();
    } catch (err) {
      setPin("");
      setError(err.message);
    } finally {
      setWorking(false);
    }
  };
  return (
    <form className="box warm stack" onSubmit={send}>
      <label className="field">Table PIN
        <input className="input pin" inputMode="numeric" autoComplete="off" required minLength={4} maxLength={4} pattern="[0-9]{4}"
               value={pin} onChange={(e) => setPin(e.target.value.replace(/\D/g, ""))} />
        <span className="hint">4 digit ka PIN waiter se poochein. Sirf ek baar likhna hai.</span>
      </label>
      {error && <div className="alert" role="alert">{error}</div>}
      <button className="btn" disabled={working || pin.length !== 4}>{working ? "Check ho raha hai…" : "PIN lagayein"}</button>
    </form>
  );
}

export default function Table() {
  const app = useApp();
  const t = app.table;
  const [working, setWorking] = useState(null);
  const verified = !!t?.verified;
  useEffect(() => {
    if (!verified) return undefined;
    const timer = setInterval(() => {
      if (document.visibilityState === "visible") api.table(app.sid).then((d) => app.patch({ table: d.table })).catch(() => {});
    }, 15000);
    return () => clearInterval(timer);
  }, [verified, app.sid]); // eslint-disable-line react-hooks/exhaustive-deps

  const step = async (key, call) => {
    setWorking(key);
    try {
      app.applyView(await call());
    } catch (e) {
      app.toast(e.message, "error");
    } finally {
      setWorking(null);
    }
  };
  if (!t) {
    return (
      <div className="screen"><Header />
        <div className="center">
          <p className="muted">Table ka QR code scan karein, ya menu se order karein.</p>
          <button className="btn outline" style={{ maxWidth: 260 }} onClick={() => app.go("/menu")}>Menu dekhein</button>
        </div>
      </div>
    );
  }
  const asked = (kind) => t.asked.includes(kind);
  return (
    <div className="screen">
      <Header />
      <main className="scroll">
        <div className="hello"><h1>{t.label}</h1><p>{t.branch.name}</p></div>
        {t.ended && <div className="note" role="status">Shukriya! Is table ka bill ho gaya hai. Aur order karna hai to waiter se naya PIN lein.</div>}
        {t.room && <div className="note">ℹ️ {t.room} <span className="muted">Yeh bill mein alag line par nazar aaye ga.</span></div>}
        <button className="btn" onClick={() => app.go("/menu")}>{t.orders.length ? "Aur order karein" : "Menu dekhein aur order karein"}</button>
        {!verified && <PinForm />}
        {verified && (
          <>
            <section className="box stack" aria-label="Table ke orders" style={{ gap: 10 }}>
              <h2 className="label" style={{ margin: 0 }}>Is table ke orders</h2>
              {!t.orders.length && <p className="muted" style={{ margin: 0 }}>Abhi koi order nahi. Order yahan nazar aaye ga.</p>}
              {t.orders.map((o) => (
                <div key={o.no}>
                  <div className="line-sum" style={{ fontWeight: 600 }}><span>{o.paid ? "Paid" : o.status_text}</span><span>{rs(o.total_pkr)}</span></div>
                  <div className="muted">{o.items.join(", ")}</div>
                </div>
              ))}
              {t.total_pkr > 0 && <><div className="divider" />
                <div className="line-sum" style={{ fontWeight: 600, fontSize: 16 }}><span>Total</span><span>{rs(t.total_pkr)}</span></div>
                <p className="muted" style={{ margin: 0 }}>Discount, tax ya room charge ho to bill mein nazar aaye ga.</p></>}
            </section>
            {(t.pay || []).map((p) => (
              <section className="box stack" key={p.bill_no} aria-label="QR se payment" style={{ gap: 8, textAlign: "center", alignItems: "center" }}>
                <h2 className="label" style={{ margin: 0 }}>Bank app se pay karein</h2>
                <img src={p.image} alt={`Raast QR code, ${rs(p.amount)}`} style={{ width: 220, height: 220, maxWidth: "100%" }} />
                <strong>{rs(p.amount)}</strong>
                <p className="muted" style={{ margin: 0 }}>Naam check karein: <b>{p.title}</b><br />Isi phone se pay karna ho to screenshot le kar bank app mein scan karein.</p>
              </section>
            ))}
            {t.pay?.length > 0 && (
              <button className="btn" disabled={!!working || asked("paid")} onClick={() => step("paid", () => api.tableAsk(app.sid, "paid"))}>
                {asked("paid") ? "Staff payment check kar raha hai" : "Maine pay kar diya"}
              </button>
            )}
            <div className="row">
              <button className="btn outline" disabled={!!working || asked("waiter")} onClick={() => step("waiter", () => api.tableAsk(app.sid, "waiter"))}>
                {asked("waiter") ? "Waiter aa raha hai" : "Waiter ko bulayein"}
              </button>
              <button className="btn outline" disabled={!!working || asked("bill") || !t.total_pkr} onClick={() => step("bill", () => api.tableAsk(app.sid, "bill"))}>
                {asked("bill") ? "Bill aa raha hai" : "Bill mangwayein"}
              </button>
            </div>
          </>
        )}
        <button className="btn ghost" disabled={!!working} onClick={() => step("leave", () => api.leaveTable(app.sid)).then(() => app.go("/"))}>Main is table par nahi hoon</button>
      </main>
      <CartBar />
    </div>
  );
}
