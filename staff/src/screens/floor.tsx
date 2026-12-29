// Front of house: the tables now, and the bookings of a day.
import qrcode from "qrcode-generator";
import { useState } from "react";
import { printPage } from "../device";
import type { Row } from "../api";
import { day, howLong, plural, today } from "../format";
import { useAct, useMay, useScreen, useShared } from "../state";
import { Button, Card, Dialog, Empty, Loaded, Note, Num, Page, Pill, Select, Tabs, Text, useForm, useSlow, type Tone } from "../ui";

const CANCEL = ["Guest called to cancel", "Restaurant closed", "Booked by mistake", "Other"];
const STATE: Record<string, [string, Tone]> = { free: ["Free", "ok"], occupied: ["Occupied", "plain"], reserved: ["Reserved soon", "warn"], inactive: ["Not in use", "plain"] };

/** Free tables that suit the party, now or at a time; a tap books or seats there. */
function TablePicker({ party, date, time, verb, pick, busy }: { party: number; date?: string; time?: string; verb: string; pick: (tables?: number[]) => void; busy: boolean }) {
  const o = useScreen("tables", { party: useSlow(party || 1), date, time });
  if (o.error) return <Note tone="warn">{o.error}</Note>;
  if (!o.data) return <p className="muted">Looking for free tables…</p>;
  const d = o.data;
  const choices = d.tables.length ? d.tables.map((t: Row) => ({ nos: [t.table_no], name: t.label, note: `${t.seats} seats${t.area ? ` · ${t.area}` : ""}` }))
    : (d.joined ?? []).map((g: Row) => ({ nos: g.table_nos, name: `Tables ${g.table_nos.join(" + ")}`, note: `${g.seats} seats together` }));
  if (!choices.length) return <Note tone="warn">No table for {party} guests is free {time ? "at that time" : "now"}.</Note>;
  return (
    <div className="stack">
      {!d.tables.length ? <Note>No single table is big enough. These neighbouring tables can be joined.</Note> : !d.best_fit && <Note>No {d.best_size}-seat table is free. These {d.size}-seat tables are.</Note>}
      <div className="grid three stats">{choices.map((c: Row) => <button key={c.nos.join()} type="button" className="card" disabled={busy} onClick={() => pick(c.nos)}><b>{c.name}</b><span className="muted small">{c.note}</span><span className="ok-text small">{verb} here</span></button>)}</div>
      <Button busy={busy} onClick={() => pick()}>{verb} at any free table</Button>
    </div>
  );
}

export function Floor() {
  const screen = useScreen("floor", {}, 12), { act, busy } = useAct(), may = useMay(), { go } = useShared();
  const [show, setShow] = useState("all"), [walk, setWalk] = useState(false), [codes, setCodes] = useState(false);
  const set = (r: Row, status: string) => act("booking.status", { reservation_no: r.no, status }, r.no);
  return (
    <Loaded of={screen}>{(d) => {
      const n = (s: string) => d.tables.filter((t: Row) => t.state === s).length, asked = d.tables.flatMap((t: Row) => t.asked.map((a: Row) => ({ ...a, label: t.label }))).sort((a: Row, b: Row) => b.minutes - a.minutes), rows = d.tables.filter((t: Row) => show === "all" || t.state === show);
      return (
        <Page title="Floor" sub={`${plural(d.tables.length, "table")}. Seat walk-ins, seat bookings and clear tables.`} actions={<><Button icon="qr" onClick={() => setCodes(true)}>QR codes</Button><Button kind="main" icon="add" onClick={() => setWalk(true)}>Seat walk-in</Button></>}>
          {asked.length > 0 && <Card tone="warn"><h2>Tables that need you</h2><div className="list">{asked.map((a: Row) => <div key={a.id} className="list-row"><span><b>{a.label}</b> {a.kind === "bill" ? "wants the bill" : "calls the waiter"}<br /><small className="muted">{a.minutes ? `${howLong(a.minutes)} ago` : "Just now"}</small></span><span className="row">{a.kind === "bill" && may("bills.manage") && <Button onClick={() => go("bills")}>Go to bill</Button>}<Button kind="main" busy={busy === a.id} onClick={() => act("table.done", { id: a.id }, a.id)}>Done</Button></span></div>)}</div></Card>}
          <Tabs label="Show tables" value={show} onChange={setShow} options={[["all", "All", d.tables.length], ["free", "Free", n("free")], ["occupied", "Occupied", n("occupied")], ["reserved", "Reserved soon", n("reserved")]]} />
          <div className="grid six even">{rows.map((t: Row) => {
            const [text, tone] = STATE[t.state] ?? [t.state, "plain"], r = t.seated ?? t.next;
            return (
              <Card key={t.no} tone={t.state === "reserved" ? "warn" : undefined}>
                <div className="row between"><h3>{t.label}</h3><small className="muted">{t.seats} seats</small></div>
                <div className="row between"><Pill tone={tone}>{text}</Pill>{t.pin && <span className="small">PIN <b className="table-pin">{t.pin}</b></span>}</div>
                {t.seated && <p className="small"><b>{t.seated.guest}</b><br />{plural(t.seated.party, "guest")} · {howLong(t.seated.seated_minutes)}</p>}
                {!t.seated && t.orders.length > 0 && <p className="small">Open order: {t.orders.join(", ")}</p>}
                {!t.seated && t.unpaid && <p className="small bad-text">Not paid yet</p>}
                {t.next && <p className="small muted">Next {t.next.time}: {t.next.guest}, {t.next.party} guests{t.next.tables.length > 1 && ` (tables ${t.next.tables.join(" + ")})`}</p>}
                {!r && !t.orders.length && <p className="small muted">{t.state === "free" ? "Ready for walk-in" : ""}</p>}
                {t.seated && <><Button busy={busy === t.seated.no} onClick={() => set(t.seated, "COMPLETED")}>Clear table</Button>{may("bills.manage") && t.orders.length > 0 && <Button kind="quiet" onClick={() => go("bills")}>Go to bill</Button>}</>}
                {!t.seated && (t.unpaid || t.orders.length > 0) && may("bills.manage") && <Button kind="quiet" onClick={() => go("bills")}>Go to bill</Button>}
                {t.pin && !t.seated && <Button kind="quiet" busy={busy === `pin${t.no}`} onClick={() => act("table.new_pin", { table_no: t.no }, `pin${t.no}`)}>New PIN</Button>}
                {!t.seated && t.next && t.state === "reserved" && <div className="buttons"><Button kind="main" busy={busy === t.next.no} onClick={() => set(t.next, "SEATED")}>Seat</Button>{may("reservations.manage") && <Button onClick={() => set(t.next, "NO_SHOW")}>No-show</Button>}</div>}
              </Card>);
          })}</div>
          {!rows.length && <p className="card muted">No table is in this state.</p>}
          {codes && <Codes onClose={() => setCodes(false)} />}
          {walk && <WalkIn onClose={() => setWalk(false)} />}
        </Page>
      );
    }}</Loaded>
  );
}
const svg = (url: string) => { const q = qrcode(0, "M"); q.addData(url); q.make(); return q.createSvgTag({ cellSize: 4, margin: 0, scalable: true }); };
const safe = (s: unknown) => String(s ?? "").replace(/[&<>"]/g, (c) => `&#${c.charCodeAt(0)};`);
/** Six cards on an A4 page: cut them out and put one on each table. */
const cards = (rows: Row[], branch: string) => `<!doctype html><meta charset="utf-8"><title>Table QR codes</title><style>
@page{size:A4;margin:10mm}*{box-sizing:border-box}body{margin:0;font-family:system-ui,"Segoe UI",sans-serif;color:#111;display:grid;grid-template-columns:1fr 1fr;gap:6mm}
section{height:86mm;border:1px dashed #999;padding:5mm;text-align:center;break-inside:avoid;display:flex;flex-direction:column;align-items:center;justify-content:space-between}
svg{width:42mm;height:42mm}h1{font-size:22pt;margin:0;line-height:1}p{margin:0;font-size:10pt;line-height:1.35}small{font-size:8pt;color:#444}</style>${rows.map((t) => `<section><p><b>Urban Tandoor &amp; Grill</b><br><small>${safe(branch)}</small></p>${svg(t.url)}<h1>${safe(t.label)}</h1><p>Scan karein, menu dekhein aur order karein.<br><b>Table PIN waiter se lein.</b></p></section>`).join("")}`;
function Codes({ onClose }: { onClose: () => void }) {
  const screen = useScreen("table-qr"), [pick, setPick] = useState("");
  return (
    <Dialog title="QR codes for the tables" onClose={onClose}>
      <Loaded of={screen}>{(d) => { const rows = pick ? d.tables.filter((t: Row) => String(t.no) === pick) : d.tables, one = rows[0]; return (<>
        <p className="muted">Guests scan the code, see the menu and order. The code never changes, so print it once. The PIN is not on the card: the waiter tells it to the guests.</p>
        <Select label="Which table" value={pick} onChange={setPick} options={[["", `All ${d.tables.length} tables at ${d.branch}`], ...d.tables.map((t: Row) => [String(t.no), t.label] as [string, string])]} />
        {one && <div className="qr-card"><div aria-hidden="true" dangerouslySetInnerHTML={{ __html: svg(one.url) }} /><b>{one.label}</b><a href={one.url} target="_blank" rel="noreferrer">Open this table's page</a></div>}
        <Button kind="main" icon="print" disabled={!one} onClick={() => printPage(cards(rows, d.branch))}>{pick ? "Print this card" : `Print ${d.tables.length} cards`}</Button></>); }}</Loaded>
    </Dialog>
  );
}
function WalkIn({ onClose }: { onClose: () => void }) {
  const { act, busy } = useAct(), [f, set] = useForm({ party: "2", name: "" });
  return (
    <Dialog title="Seat walk-in guests" onClose={onClose} wide>
      <div className="row two"><Num label="Guests" min={1} step={1} value={f.party} onChange={set("party")} /><Text label="Name (optional)" value={f.name} onChange={set("name")} /></div>
      <TablePicker party={Number(f.party)} verb="Seat" busy={!!busy} pick={async (tables) => { if (await act("table.walk_in", { party: Number(f.party), name: f.name, tables })) onClose(); }} />
    </Dialog>
  );
}

const TONE: Record<string, Tone> = { BOOKED: "plain", SEATED: "ok", COMPLETED: "ok", NO_SHOW: "bad", CANCELLED: "bad" };
export function Reservations() {
  const [date, setDate] = useState(today()), screen = useScreen("reservations", { day: date }, 20), { act, busy } = useAct(), may = useMay();
  const [add, setAdd] = useState(false), [cancel, setCancel] = useState<Row | null>(null);
  const set = (r: Row, status: string) => act("booking.status", { reservation_no: r.no, status }, r.no);
  const which = date === today() ? "today" : date === today(1) ? "tomorrow" : "other";
  return (
    <Page title="Reservations" sub={screen.data ? `${plural(screen.data.rows.length, "booking")} on ${day(date)}` : " "} actions={<Button kind="main" icon="add" onClick={() => setAdd(true)}>New booking</Button>}>
      <div className="row"><Tabs label="Day" value={which} onChange={(v) => setDate(v === "tomorrow" ? today(1) : today())} options={[["today", "Today"], ["tomorrow", "Tomorrow"]]} />
        <input type="date" aria-label="Pick a date" style={{ width: "auto" }} value={date} min={today(-30)} max={screen.data?.last_day} onChange={(e) => e.target.value && setDate(e.target.value)} /></div>
      <Loaded of={screen}>{(d) => {
        const hours = [...new Set<string>(d.rows.map((r: Row) => r.time.slice(0, 2)))];
        return (
          <>
            {!d.rows.length && <Empty title="No bookings on this day" icon="book" />}
            {hours.map((h) => <section key={h} className="stack"><h2>{h}:00</h2>{d.rows.filter((r: Row) => r.time.startsWith(h)).map((r: Row) => (
              <Card key={r.no}><div className="row between">
                <div><b>{r.time} · {r.guest}</b><p className="muted small">{plural(r.party, "guest")} · {r.tables.length > 1 ? "Tables" : "Table"} {r.tables.join(" + ")}{r.phone && <> · <a href={`tel:${r.phone}`}>{r.phone}</a></>} · {r.no}</p></div>
                <Pill tone={TONE[r.status]}>{r.status_text}</Pill></div>
                {r.note && <Note tone="warn" icon="info">{r.note}</Note>}
                {r.status === "BOOKED" && <div className="row">{may("floor.manage") && <Button kind="main" busy={busy === r.no} onClick={() => set(r, "SEATED")}>Seat</Button>}<Button onClick={() => set(r, "NO_SHOW")}>No-show</Button><Button kind="quiet" onClick={() => setCancel(r)}>Cancel booking</Button></div>}
                {r.status === "SEATED" && may("floor.manage") && <div className="row"><Button busy={busy === r.no} onClick={() => set(r, "COMPLETED")}>Clear table</Button></div>}
              </Card>))}</section>)}
            {d.blocked.length > 0 && <Card><h2>Numbers that can't book online</h2><p className="muted">They missed too many bookings in the last 90 days. You can still book for them with New booking.</p>
              <div className="list">{d.blocked.map((b: Row) => <div key={b.phone} className="list-row"><span><b>{b.name}</b> · <a href={`tel:${b.phone}`}>{b.phone}</a><br /><small className="muted">Missed {plural(b.missed.length, "booking")}: {b.missed.slice(0, 4).map((m: Row) => `${day(m.date)} ${m.time}`).join(", ")}{b.missed.length > 4 && " …"}</small></span><Button busy={busy === b.phone} onClick={() => act("booking.allow", { phone: b.phone }, b.phone)}>Allow online booking again</Button></div>)}</div></Card>}
            {add && <NewBooking date={date} d={d} onClose={() => setAdd(false)} />}
          </>
        );
      }}</Loaded>
      {cancel && <CancelBooking r={cancel} onClose={() => setCancel(null)} />}
    </Page>
  );
}
function CancelBooking({ r, onClose }: { r: Row; onClose: () => void }) {
  const { act, busy } = useAct(), [f, set] = useForm({ reason: CANCEL[0], detail: "" });
  return (
    <Dialog title="Cancel booking" onClose={onClose}><p className="muted">{r.guest}, {day(r.date)} {r.time}, {plural(r.party, "guest")}</p>
      <Select label="Reason" value={f.reason} onChange={set("reason")} options={CANCEL} /><Text label="Details (optional)" value={f.detail} onChange={set("detail")} />
      <div className="buttons"><Button onClick={onClose}>Keep it</Button><Button kind="danger" busy={!!busy} onClick={async () => { if (await act("booking.status", { reservation_no: r.no, status: "CANCELLED", ...f })) onClose(); }}>Cancel booking</Button></div></Dialog>
  );
}
function NewBooking({ date, d, onClose }: { date: string; d: Row; onClose: () => void }) {
  const { act, busy } = useAct(), [f, set] = useForm({ date: date < today() ? today() : date, time: "20:00", party: "2", name: "", phone: "", note: "" });
  const times: string[] = []; for (let m = 0; m < 1440; m += d.slot_minutes) times.push(`${String(Math.floor(m / 60)).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`);
  return (
    <Dialog title="New booking" onClose={onClose} wide>
      <div className="row three"><Text label="Date" type="date" value={f.date} min={today()} max={d.last_day} onChange={set("date")} /><Select label="Time" value={f.time} onChange={set("time")} options={times} /><Num label="Guests" min={1} step={1} value={f.party} onChange={set("party")} /></div>
      <div className="row two"><Text label="Guest name" value={f.name} onChange={set("name")} /><Text label="Mobile number" type="tel" value={f.phone} onChange={set("phone")} placeholder="0300 1234567" /></div>
      <Text label="Note (optional)" value={f.note} onChange={set("note")} />
      <TablePicker party={Number(f.party)} date={f.date} time={f.time} verb="Book" busy={!!busy} pick={async (tables) => { if (await act("booking.create", { ...f, party: Number(f.party), tables })) onClose(); }} />
    </Dialog>
  );
}
