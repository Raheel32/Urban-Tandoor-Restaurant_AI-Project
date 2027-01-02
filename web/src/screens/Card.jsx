// MY STAMP CARD (#/card): the stamps, the QR code for the counter, the wheel and the friend link (docs/STAMP_CARD.md).
import qrcode from "qrcode-generator";
import { useCallback, useEffect, useRef, useState } from "react";
import { api, rs, store } from "../api.js";
import { useApp } from "../state.jsx";
import { OrderBar, TitleBar } from "../components/ui.jsx";
import { Stamps } from "../components/StampCard.jsx";
import { Wheel } from "../components/Wheel.jsx";

const picture = (text) => {
  const q = qrcode(0, "M");
  q.addData(text);
  q.make();
  return q.createSvgTag({ cellSize: 4, margin: 0, scalable: true });
};
const RENEW_SECONDS = 60;          // fetch a new code when the old one has less than this left

export default function Card() {
  const app = useApp();
  const [card, setCard] = useState(null);
  const [error, setError] = useState(null);
  const [wheel, setWheel] = useState(null);       // the prizes, kept on the screen after the spin is used
  const until = useRef(0);

  const load = useCallback(async () => {
    try {
      const c = await api.card();
      until.current = Date.now() + (c.member?.seconds || 300) * 1000;
      setCard(c);
      app.patch((old) => (old.me ? { me: { ...old.me, loyalty: c.loyalty } } : {}));      // home and the hub show the same stamps
      setError(null);
      if (c.spin?.ready) setWheel((old) => old || c.spin.prizes);
    } catch (e) {
      if (e.status === 401) {                          // the login expired: forget it, or the login page would send us back here
        store.set("ut_token", null);
        app.patch({ account: null, me: null });
        app.swap("/login/card");
        return;
      }
      setError(e.message);
    }
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (!app.account) { app.swap("/login/card"); return undefined; }
    load();
    // Look every 10 seconds while the card is on the screen: a new code in time, and the stamp appears after the scan.
    const timer = setInterval(() => { if (document.visibilityState === "visible") load(); }, 10_000);
    const back = () => { if (document.visibilityState === "visible" && until.current - Date.now() < RENEW_SECONDS * 1000) load(); };
    document.addEventListener("visibilitychange", back);
    return () => { clearInterval(timer); document.removeEventListener("visibilitychange", back); };
  }, [load]); // eslint-disable-line react-hooks/exhaustive-deps

  if (!card) {
    return (
      <div className="screen"><TitleBar title="Stamp card" to="/" />
        <div className="center">{error ? <><p>{error}</p><button className="btn" style={{ maxWidth: 260 }} onClick={load}>Dobara koshish karein</button></> : <div className="spinner" aria-label="Loading" />}</div>
      </div>
    );
  }
  const p = card.loyalty;
  const bonusOn = p.enabled && p.orders_to_bonus != null && p.bonus_points > 0;
  const expired = card.member && until.current < Date.now();     // no internet for a while: do not show a dead code
  return (
    <div className="screen">
      <TitleBar title="Stamp card" to="/" />
      <main className="scroll">
        {!p.enabled && <div className="note">Stamp card aur points abhi band hain. Aap ka balance mehfooz hai.</div>}
        {p.enabled && (
          <section className="stamp-card" aria-label="Stamp card">
            <div className="stamp-head"><strong>Urban Tandoor</strong><span>{(app.me?.name || app.account?.name || "").split(" ")[0]}</span></div>
            {bonusOn && <Stamps have={p.stamps} every={p.bonus_every} />}
            {bonusOn && <p>{p.orders_to_bonus} aur {p.orders_to_bonus === 1 ? "stamp" : "stamps"}, phir <strong>Rs. {p.bonus_points} ke points</strong></p>}
            {card.member && (
              <div className="stamp-qr">
                {expired ? <p>Internet nahi hai. Connection aate hi naya code aaye ga.</p>
                  : <><div aria-hidden="true" dangerouslySetInnerHTML={{ __html: picture(card.member.code) }} /><span className="mono">{card.member.code}</span></>}
              </div>
            )}
            <p className="small">Bill dete waqt counter par yeh code dikhayein. App se kiye gaye orders khud gin liye jate hain.</p>
          </section>
        )}

        {wheel && <Wheel prizes={wheel} onDone={() => { load(); app.loadMe(); }} />}

        <section className="box warm line-sum" aria-label="Points">
          <span><strong>{p.points.toLocaleString("en-PK")} points</strong><br /><span className="muted">{p.locked ? "Yeh points abhi band hain. Kholne ke liye isi number se humein WhatsApp pe ek message bhejein." : p.points >= p.min_points ? `Agle order pe ${rs(p.points)} tak ki bachat` : `${p.min_points} points se use kar sakte hain`}</span></span>
          <button type="button" className="pill-add" style={{ flexShrink: 0 }} onClick={() => app.go("/account")}>Tafseel</button>
        </section>

        {card.referral && <Friends r={card.referral} />}

        {bonusOn && <p className="muted" style={{ fontSize: 13, margin: 0 }}>Rs. {p.bonus_min_order_pkr} ya zyada ka har mukammal order = 1 stamp.{p.cards_full > 0 ? ` Ab tak ${p.cards_full} card poore.` : ""}</p>}
      </main>
      <OrderBar />
    </div>
  );
}

function Friends({ r }) {
  const app = useApp();
  const words = `Urban Tandoor se pehla order karo, hum dono ko ek stamp milega: ${r.link}`;
  const copy = async () => {
    try { await navigator.clipboard.writeText(r.link); app.toast("Link copy ho gaya."); } catch { app.toast(r.link); }
  };
  return (
    <section className="box stack" aria-label="Refer a friend" style={{ gap: 10 }}>
      <h2 className="box-title">Dost ko bulayein</h2>
      <p className="muted" style={{ margin: 0 }}>Naya dost aap ke link se account banaye. Us ke pehle order ke baad aap dono ko 1 extra stamp.</p>
      <a className="btn" href={`https://wa.me/?text=${encodeURIComponent(words)}`} target="_blank" rel="noopener noreferrer">WhatsApp par bhejein</a>
      <button type="button" className="btn ghost" onClick={copy}>Link copy karein</button>
      {(r.done > 0 || r.waiting > 0) && <p className="muted" style={{ margin: 0 }}>{r.done} dost aa chuke{r.waiting > 0 ? `, ${r.waiting} ke pehle order ka intezar` : ""}.</p>}
    </section>
  );
}
