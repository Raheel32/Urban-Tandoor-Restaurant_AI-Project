// BRANCHES: the branches (live: "Open now"), a REAL booking form (free times come from the tables in the database, and the
// booking appears on the staff app's Reservations screen), maps and the delivery areas.
import { useEffect, useMemo, useState } from "react";
import { mount } from "../start.jsx";
import { api, useData } from "../api.js";
import { mapsEmbed, pkr } from "../config.js";
import { BranchCard, LoadError, Loading, Page, PageHero } from "../ui.jsx";

const today = () => new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Karachi" }).format(new Date());      // 2026-12-31
const clock = (hhmm) => { const [h, m] = hhmm.split(":").map(Number); return `${h % 12 || 12}:${String(m).padStart(2, "0")} ${h < 12 ? "AM" : "PM"}`; };
// A random key per form: pressing "Reserve" twice (or a slow connection) still books one table.
const newKey = () => Array.from(crypto.getRandomValues(new Uint8Array(16)), (n) => n.toString(16).padStart(2, "0")).join("");

const STATE = { free: "free", taken: "already taken", small: "too small for your group", bigger: "kept for bigger groups" };
// Every table at the chosen time. The guest may pick a green one, or leave it to us.
function TableMap({ map, pick, onPick }) {
  const areas = [...new Set(map.tables.map((t) => t.area))];
  return (
    <fieldset className="map-box">
      <legend>Your table (optional)</legend>
      {map.joined ? <p className="muted small">For {map.party_size} guests we put tables together, so we choose them for you.</p> : (
        <>
          <button type="button" className="any-table" aria-pressed={!pick} onClick={() => onPick(null)}>Any free table</button>
          {areas.map((area) => (
            <div key={area}>
              {areas.length > 1 && <p className="muted small" style={{ margin: "0 0 8px" }}>{area}</p>}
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
          <div className="map-key muted"><span className="free" />Free<span className="taken" />Taken<span className="other" />Not for your group size</div>
        </>
      )}
    </fieldset>
  );
}

function BookingForm({ branches, branch, setBranch }) {
  const [form, setForm] = useState({ date: today(), guests: 4, time: "", name: "", phone: "" });
  const [free, setFree] = useState(null);               // {times, max_party, last_date} or null while loading
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);
  const [booked, setBooked] = useState(null);
  const [key, setKey] = useState(newKey);
  const [fresh, setFresh] = useState(0);                // +1 = ask for the free times again
  const [map, setMap] = useState(null);                 // the tables at the chosen time
  const [pick, setPick] = useState(null);               // a table number, or null = any free table
  const set = (name) => (e) => setForm((old) => ({ ...old, [name]: e.target.value }));

  useEffect(() => {                                     // another branch, day or group size: other free times
    if (!branch || !form.date) return undefined;
    let alive = true;
    setFree(null);
    api.tables(branch, form.date, form.guests).then((data) => {
      if (!alive) return;
      setError(null);
      setFree(data);
      setForm((old) => ({ ...old, time: data.times.includes(old.time) ? old.time
        : data.times.find((t) => t >= "20:00") || data.times[0] || "" }));          // suggest dinner time
    }).catch((e) => { if (alive) { setFree({ times: [] }); setError(e.message); } });
    return () => { alive = false; };
  }, [branch, form.date, form.guests, fresh]);
  useEffect(() => {
    setMap(null);
    setPick(null);
    if (!free || !free.times.includes(form.time)) return undefined;
    let alive = true;
    api.tableMap(branch, form.date, form.time, form.guests).then((m) => alive && setMap(m)).catch(() => {});       // no map: any free table
    return () => { alive = false; };
  }, [free, form.time]); // eslint-disable-line react-hooks/exhaustive-deps

  const send = async (e) => {
    e.preventDefault();
    if (busy || !form.time) return;
    setBusy(true);
    setError(null);
    try {
      setBooked({ ...(await api.book({ ...form, guests: Number(form.guests), branch, key, table_no: pick })), picked: !!pick });
      setKey(newKey());
    } catch (err) {
      setError(err.message);
      if (err.status === 409) { setFresh((n) => n + 1); setKey(newKey()); }          // somebody took the table: show what is left
    } finally {
      setBusy(false);
    }
  };

  if (booked) {
    return (
      <div className="panel" id="book">
        <div className="done" role="status">
          <h2 className="h-md">Your table is booked</h2>
          <p><strong>{booked.branch}</strong>, {booked.date} at {clock(booked.time)}, {booked.party_size} {booked.party_size === 1 ? "guest" : "guests"}{booked.picked && `, ${booked.tables}`}</p>
          <p>Booking number <span className="mono">{booked.reservation_no}</span></p>
          <p className="small">Please arrive by {clock(booked.please_arrive_by)}. After that the table may go to other guests. To change or cancel, call the branch.</p>
        </div>
        <button type="button" className="btn btn-ghost" style={{ marginTop: 16 }} onClick={() => { setBooked(null); setFresh((n) => n + 1); }}>Book another table</button>
      </div>
    );
  }
  const none = free && !free.times.length;
  return (
    <form className="panel form" id="book" onSubmit={send}>
      <div><h2 className="h-md">Book a table</h2><p className="muted small">You see only times with a free table. Confirmed straight away.</p></div>
      <label className="field">Branch
        <select value={branch} onChange={(e) => setBranch(e.target.value)}>{branches.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}</select>
      </label>
      <label className="field">Day
        <input type="date" value={form.date} min={today()} max={free?.last_date} onChange={set("date")} required />
      </label>
      <div className="form-2">
        <label className="field">Guests
          <select value={form.guests} onChange={set("guests")}>
            {Array.from({ length: free?.max_party || 12 }, (_, i) => <option key={i} value={i + 1}>{i + 1} {i ? "guests" : "guest"}</option>)}
          </select>
        </label>
        <label className="field">Time
          <select value={form.time} onChange={set("time")} disabled={!free || none} required>
            {!free ? <option value="">Checking tables…</option> : none ? <option value="">No free table</option>
              : free.times.map((t) => <option key={t} value={t}>{clock(t)}</option>)}
          </select>
        </label>
      </div>
      {none && !error && <p className="muted small">No table for {form.guests} is free on this day. Try another day or branch.</p>}
      {map && <TableMap map={map} pick={pick} onPick={setPick} />}
      <label className="field">Your name
        <input value={form.name} onChange={set("name")} maxLength={60} autoComplete="name" placeholder="e.g. Hamza Siddiqui" required minLength={2} />
      </label>
      <label className="field">Mobile number
        <input value={form.phone} onChange={set("phone")} type="tel" inputMode="tel" maxLength={20} autoComplete="tel" placeholder="0300 1234567" required />
      </label>
      {error && <p className="alert" role="alert">{error}</p>}
      <button className="btn btn-red btn-wide" type="submit" disabled={busy || !free || none}>{busy ? "Booking…" : pick ? `Reserve table ${pick}` : "Reserve table"}</button>
      <p className="muted small">More than {free?.max_party || 12} guests? Please call the branch.</p>
    </form>
  );
}

function DeliveryAreas() {
  const { data } = useData(() => api.areas());
  if (!data) return null;
  const areas = (data.areas || []).filter((a) => a.active !== false);
  return (
    <section style={{ marginTop: 64 }}>
      <h2 className="h-md" style={{ marginBottom: 16 }}>Where we deliver</h2>
      {!data.enabled || !areas.length ? (
        <p className="muted">We deliver around both branches. Enter your address at checkout and we'll confirm the delivery charge.</p>
      ) : (
        <div className="table-wrap">
          <table className="areas">
            <thead><tr><th>Area</th><th>From branch</th><th>Delivery</th><th>Minimum order</th><th>About</th></tr></thead>
            <tbody>
              {areas.map((a) => (
                <tr key={a.zone_id || `${a.branch_id}-${a.area}`}>
                  <td>{a.area}</td><td>{a.branch_name}</td>
                  <td>{a.fee_pkr ? pkr(a.fee_pkr) : "Free"}{a.free_above_pkr ? <span className="muted small"> · free above {pkr(a.free_above_pkr)}</span> : null}</td>
                  <td>{a.min_order_pkr ? pkr(a.min_order_pkr) : "None"}</td>
                  <td>{a.eta_minutes ? `${a.eta_minutes} min` : "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

function Locations() {
  const branches = useData(() => api.branches());
  const settings = useData(() => api.settings());
  const phone = settings.data?.restaurant_phone;
  const list = branches.data || [];
  const wanted = useMemo(() => new URLSearchParams(window.location.search).get("branch"), []);
  const [branch, setBranch] = useState("");
  useEffect(() => {
    if (!list.length || branch) return;
    setBranch((list.find((b) => b.id === wanted || b.name === wanted) || list[0]).id);
    if (window.location.hash === "#book") setTimeout(() => document.getElementById("book")?.scrollIntoView(), 50);   // the form exists only now
  }, [branches.data]); // eslint-disable-line react-hooks/exhaustive-deps
  const pick = (id) => { setBranch(id); document.getElementById("book")?.scrollIntoView({ block: "nearest" }); };
  return (
    <Page current="/locations/">
      <PageHero eyebrow={list.length ? `${list.length} Karachi kitchens` : "Karachi"} title="Branches & table booking">
        <p>Reserve a table here, or just walk in. Opening hours update live.</p>
      </PageHero>
      <div className="wrap" style={{ paddingBottom: 64 }}>
        {branches.error && <LoadError retry={branches.retry} what="the branches" />}
        {!branches.error && !branches.data && <Loading slow={branches.slow} rows={2} what="the branches" />}
        {list.length > 0 && (
          <>
            <div className="split">
              <div className="branch-list">
                <h2 className="h-md">Our Karachi locations</h2>
                {list.map((b) => <BranchCard key={b.id} branch={b} phone={phone} picked={b.id === branch}
                                             onPick={settings.data?.reservations_enabled === false ? undefined : () => pick(b.id)} />)}
              </div>
              {settings.data?.reservations_enabled === false
                ? <div className="panel quiet"><h2 className="h-md">Book a table</h2><p className="muted">Online booking is off right now. Please call the branch.</p></div>
                : branch && <BookingForm branches={list} branch={branch} setBranch={setBranch} />}
            </div>
            <section style={{ marginTop: 64 }}>
              <h2 className="h-md" style={{ marginBottom: 16 }}>Find us</h2>
              <div className="maps">{list.map((b) => <iframe key={b.id} className="branch-map" title={`Map of ${b.name}`} loading="lazy" src={mapsEmbed(b.address)} />)}</div>
            </section>
          </>
        )}
        <DeliveryAreas />
      </div>
    </Page>
  );
}

mount(Locations);
