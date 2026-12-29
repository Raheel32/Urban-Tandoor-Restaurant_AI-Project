// BOOK A TABLE without the AI: branch, day, guests, time, and (if you like) your own table from the map.
// The free times and tables come from the database (GET /site/tables and /site/table-map, docs/RESERVATIONS.md).
// The booking belongs to this chat, so "meri booking" and cancelling also work in the chat.
import { useEffect, useState } from "react";
import { api } from "../api.js";
import { useApp } from "../state.jsx";
import { TitleBar } from "../components/ui.jsx";

const today = () => new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Karachi" }).format(new Date());      // 2026-12-31
const clock = (t) => { const [h, m] = t.split(":").map(Number); return `${h % 12 || 12}:${String(m).padStart(2, "0")} ${h < 12 ? "AM" : "PM"}`; };
// A random key per form: pressing twice (or a slow connection) still books one table.
const newKey = () => Array.from(crypto.getRandomValues(new Uint8Array(16)), (n) => n.toString(16).padStart(2, "0")).join("");
const STATE = { free: "khali", taken: "booked", small: "chhoti", bigger: "baray group ke liye" };

function TableMap({ map, pick, onPick }) {
  const areas = [...new Set(map.tables.map((t) => t.area))];
  return (
    <div className="stack" style={{ gap: 10 }}>
      {areas.map((area) => (
        <div key={area}>
          {areas.length > 1 && <div className="muted" style={{ marginBottom: 6 }}>{area}</div>}
          <div className="table-map">
            {map.tables.filter((t) => t.area === area).map((t) => (
              <button type="button" key={t.table_no} className={`map-table ${t.state}`} disabled={t.state !== "free"} aria-pressed={pick === t.table_no}
                      aria-label={`${t.label}, ${t.seats} seats, ${STATE[t.state]}`} onClick={() => onPick(pick === t.table_no ? null : t.table_no)}>
                <strong>{t.table_no}</strong><span>{t.seats} seats</span>
              </button>
            ))}
          </div>
        </div>
      ))}
      <div className="map-key muted"><span className="free" />Khali<span className="taken" />Booked<span className="other" />Aap ke group ke liye nahi</div>
    </div>
  );
}

export default function Book() {
  const app = useApp();
  const me = app.me;
  const [f, setF] = useState({ branch: app.cart.branch?.id || app.branches[0]?.id || "", date: today(), guests: 4, time: "", name: "", phone: "", note: "" });
  const [free, setFree] = useState(null);               // {times, max_party, last_date}; null = loading
  const [map, setMap] = useState(null);
  const [pick, setPick] = useState(null);
  const [fresh, setFresh] = useState(0);                // +1 = ask again
  const [key, setKey] = useState(newKey);
  const [error, setError] = useState(null);
  const [working, setWorking] = useState(false);
  const [booked, setBooked] = useState(null);
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value });

  useEffect(() => {
    if (!f.branch || !f.date) return undefined;
    let alive = true;
    setFree(null);
    api.bookTimes(f.branch, f.date, f.guests).then((d) => {
      if (!alive) return;
      setFree(d);
      setF((old) => ({ ...old, time: d.times.includes(old.time) ? old.time : d.times.find((t) => t >= "20:00") || d.times[0] || "" }));
    }).catch((e) => { if (alive) { setFree({ times: [] }); setError(e.message); } });
    return () => { alive = false; };
  }, [f.branch, f.date, f.guests, fresh]);
  useEffect(() => {
    setMap(null);
    setPick(null);
    if (!free || !free.times.includes(f.time)) return undefined;
    let alive = true;
    api.tableMap(f.branch, f.date, f.time, f.guests).then((m) => alive && setMap(m)).catch(() => {});     // without the map: any free table
    return () => { alive = false; };
  }, [free, f.time]); // eslint-disable-line react-hooks/exhaustive-deps

  const send = async (e) => {
    e.preventDefault();
    setWorking(true);
    setError(null);
    try {
      const d = { branch: f.branch, date: f.date, time: f.time, guests: Number(f.guests), table_no: pick, note: f.note || null, key };
      if (!me) { d.name = f.name; d.phone = f.phone; }
      const data = await api.bookTable(app.sid, d);
      app.applyView(data);
      app.startChat(app.sid).catch(() => {});            // the chat knows the booking too
      setBooked({ ...data.booking, picked: !!pick });
      window.scrollTo(0, 0);
    } catch (err) {
      setError(err.message);
      if (err.status === 409) { setFresh((n) => n + 1); setKey(newKey()); }      // somebody was faster: show what is left
    } finally {
      setWorking(false);
    }
  };

  if (booked) {
    return (
      <div className="screen">
        <TitleBar title="Table booking" />
        <main className="scroll">
          <section className="box stack" role="status" style={{ gap: 6 }}>
            <h2 style={{ margin: 0 }}>Table book ho gaya</h2>
            <div><strong>{booked.branch}</strong> · {booked.date} · {clock(booked.time)} · {booked.party_size} {booked.party_size === 1 ? "guest" : "guests"}</div>
            {booked.picked && <div>{booked.tables}</div>}
            <div>Booking number <strong>{booked.reservation_no}</strong></div>
          </section>
          <div className="note">{clock(booked.please_arrive_by)} tak aa jayein, warna table kisi aur ko mil sakti hai. Pohanch kar waiter se table PIN lein, phir QR code scan kar ke order karein.</div>
          <p className="muted" style={{ margin: 0 }}>Cancel karna ho to chat mein likhein: “Meri booking cancel karni hai”.</p>
          <button className="btn" onClick={() => app.go("/")}>Theek hai</button>
        </main>
      </div>
    );
  }
  const none = free && !free.times.length;
  return (
    <div className="screen">
      <TitleBar title="Table book karein" />
      <form className="scroll" onSubmit={send}>
        <div className="chips" role="group" aria-label="Branch">
          {app.branches.map((b) => <button type="button" key={b.id} className="chip" aria-pressed={f.branch === b.id} onClick={() => setF({ ...f, branch: b.id })}>{b.name}</button>)}
        </div>
        <div className="row">
          <label className="field">Din
            <input className="input" type="date" required value={f.date} min={today()} max={free?.last_date} onChange={set("date")} />
          </label>
          <label className="field">Kitne log
            <select className="input" value={f.guests} onChange={set("guests")}>
              {Array.from({ length: free?.max_party || 12 }, (_, i) => <option key={i} value={i + 1}>{i + 1}</option>)}
            </select>
          </label>
        </div>
        <label className="field">Time
          <select className="input" required value={f.time} onChange={set("time")} disabled={!free || none}>
            {!free ? <option value="">Tables check ho rahi hain…</option> : none ? <option value="">Koi table khali nahi</option>
              : free.times.map((t) => <option key={t} value={t}>{clock(t)}</option>)}
          </select>
          <span className="hint">Sirf woh time jab table khali hai.</span>
        </label>
        {none && !error && <div className="note">Is din {f.guests} logon ke liye table khali nahi. Doosra din ya branch dekhein.</div>}
        {map && (
          <section className="stack" style={{ gap: 10 }}>
            <h2 className="label" style={{ margin: 0 }}>Table chunein (optional)</h2>
            {map.joined ? <div className="note">{f.guests} logon ke liye hum tables jor dein ge. Table hum chunein ge.</div> : (
              <>
                <button type="button" className="choice" aria-pressed={!pick} onClick={() => setPick(null)}><span className="radio" /><span><strong>Koi bhi khali table</strong></span></button>
                <TableMap map={map} pick={pick} onPick={setPick} />
              </>
            )}
          </section>
        )}
        {!me && (
          <div className="stack">
            <label className="field">Naam
              <input className="input" required minLength={2} maxLength={60} autoComplete="name" value={f.name} onChange={set("name")} />
            </label>
            <label className="field">Mobile number
              <input className="input" required type="tel" inputMode="tel" autoComplete="tel" placeholder="0300 1234567" value={f.phone} onChange={set("phone")} />
            </label>
          </div>
        )}
        <label className="field">Note (optional)
          <input className="input" maxLength={200} placeholder="birthday, high chair" value={f.note} onChange={set("note")} />
        </label>
        {error && <div className="alert" role="alert">{error}</div>}
        <button className="btn" disabled={working || !free || none}>{working ? "Book ho raha hai…" : pick ? `Table ${pick} book karein` : "Table book karein"}</button>
        <button type="button" className="btn ghost" disabled={app.sending} onClick={() => { app.go("/"); app.send("Table book karni hai"); }}>Ya AI chat se book karein</button>
      </form>
    </div>
  );
}
