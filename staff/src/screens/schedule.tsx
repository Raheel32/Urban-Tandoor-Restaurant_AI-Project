// The weekly staff schedule (app/schedule.py). Admins change it, managers look, everybody sees their own days on Home.
import { useState } from "react";
import type { Row } from "../api";
import { printPage } from "../device";
import { clock, day, howLong, plural, weekday } from "../format";
import { useAct, useScreen, useShared } from "../state";
import { Button, Card, Dialog, Empty, Loaded, Note, Page, Pill, Tabs, Text, useForm, useNarrow } from "../ui";
import { esc } from "./books";

export const slotText = (s: Row) => `${s.start} to ${s.end}`;
const shift = (date: string, n: number) => new Date(Date.parse(`${date}T00:00:00Z`) + n * 864e5).toISOString().slice(0, 10);
const cellText = (c: Row | null) => (c?.off ? "Off" : (c?.slots ?? []).map(slotText).join(", "));

export function Schedule() {
  const [start, setStart] = useState(""), [pick, setPick] = useState<string | null>(null), [edit, setEdit] = useState<[Row, string] | null>(null), [shifts, setShifts] = useState(false);
  const screen = useScreen("schedule", { start }), { act, busy } = useAct(), { branch, say } = useShared(), narrow = useNarrow();
  return (
    <Loaded of={screen}>{(d) => {
      const planned = d.rows.some((r: Row) => d.dates.some((x: string) => r.days[x]?.slots.length || r.days[x]?.off)), one = pick && d.dates.includes(pick) ? pick : d.dates.includes(d.today) ? d.today : d.dates[0];
      const can = (x: string) => d.can_edit && x >= d.first && x <= d.last, title = `${day(d.dates[0])} to ${day(d.dates[6])}`;
      const text = () => [`Schedule ${branch.name}, ${title}`, ...d.dates.map((x: string) => `\n*${weekday(x, true)}*\n` + (d.rows.filter((r: Row) => r.days[x]?.slots.length).map((r: Row) => `${r.name}: ${cellText(r.days[x])}`).join("\n") || "Nobody"))].join("\n");
      const cell = (r: Row, x: string) => { const c = r.days[x], inside = <>{c?.off ? <span className="muted">Off</span> : (c?.slots ?? []).map((s: Row, i: number) => <span key={i} className="slot">{s.name && <b>{s.name}</b>}{slotText(s)}</span>)}
        {c?.note && <small className="muted">{c.note}</small>}{c?.missing && <small className="bad-text">Did not check in</small>}{c?.came && <small className="muted">Came {clock(c.came)}</small>}{!c?.off && !c?.slots?.length && !c?.came && <span className="muted">{can(x) ? "+" : "–"}</span>}</>;
        return can(x) ? <button type="button" className={`plan ${c?.slots?.length ? "on" : ""}`} aria-label={`${r.name}, ${weekday(x, true)}: ${cellText(c) || "empty"}. Change`} onClick={() => setEdit([r, x])}>{inside}</button> : <div className={`plan ${c?.slots?.length ? "on" : ""}`}>{inside}</div>; };
      return (
        <Page sub={d.can_edit ? "Tap a day to plan it. Everybody sees their own days on their Home screen at once." : "You can look here. An admin changes the schedule."} actions={d.can_edit && <Button icon="clock" onClick={() => setShifts(true)}>Ready shifts</Button>}>
          <div className="row"><Button icon="back" aria-label="The week before" onClick={() => setStart(shift(d.monday, -7))} /><h2>{title}</h2><Button icon="arrow" aria-label="The week after" onClick={() => setStart(shift(d.monday, 7))} />
            {!d.dates.includes(d.today) && <Button onClick={() => setStart("")}>This week</Button>}</div>
          <div className="buttons">{d.can_edit && d.dates[6] >= d.today && <Button busy={busy === "schedule.copy"} onClick={() => act("schedule.copy", { start: d.monday })}>Copy the week before</Button>}
            {planned && <><Button icon="print" onClick={() => printPage(weekPage(d, branch.name, title))}>Print</Button><Button onClick={() => navigator.clipboard?.writeText(text()).then(() => say("Copied. Paste it into your WhatsApp group.", "ok"))}>Copy for WhatsApp</Button></>}</div>
          {!d.rows.length ? <Empty title="Nobody works at this branch yet">Add people under Admin, Staff and PINs.</Empty> : narrow ? <>
            <Tabs label="Day" value={one} onChange={setPick} options={d.dates.map((x: string) => [x, weekday(x), d.working[x]] as [string, string, number])} />
            <h3>{weekday(one, true)}, {day(one)}</h3>
            <div className="stack">{d.rows.map((r: Row) => <Card key={r.username}><div className="day-row"><span><b>{r.name}</b>{r.role && <><br /><small className="muted">{r.role}</small></>}</span>{cell(r, one)}</div></Card>)}</div></>
            : <div className="card table week"><table><thead><tr><th>Name</th>{d.dates.map((x: string) => <th key={x} aria-current={x === d.today ? "date" : undefined}>{weekday(x)} {Number(x.slice(8))}<br /><small className="muted">{plural(d.working[x], "person", "people")}</small></th>)}<th className="right">Hours</th></tr></thead>
              <tbody>{d.rows.map((r: Row) => <tr key={r.username}><td className="main">{r.name}{r.role && <><br /><small className="muted">{r.role}</small></>}</td>{d.dates.map((x: string) => <td key={x}>{cell(r, x)}</td>)}<td className="right">{r.minutes ? howLong(r.minutes) : "–"}</td></tr>)}</tbody></table></div>}
          <p className="muted small">This is a plan. Salaries count the real hours from Attendance.</p>
          {edit && <Edit key={`${edit[0].username}${edit[1]}`} r={edit[0]} date={edit[1]} d={d} onClose={() => setEdit(null)} />}
          {shifts && <Shifts d={d} onClose={() => setShifts(false)} />}
        </Page>);
    }}</Loaded>
  );
}

function Edit({ r, date, d, onClose }: { r: Row; date: string; d: Row; onClose: () => void }) {
  const c = r.days[date], { act, busy } = useAct(), [f, set] = useForm<Row>({ slots: c?.slots ?? [], note: c?.note ?? "" });
  const save = async (body: Row) => { if (await act("schedule.save", { username: r.username, date, ...body })) onClose(); };
  const change = (i: number, x: Row) => set("slots")(f.slots.map((s: Row, j: number) => (j === i ? { ...s, name: null, ...x } : s))), ready = f.slots.length > 0 && f.slots.every((s: Row) => s.start && s.end);
  return (
    <Dialog title={`${r.name}, ${weekday(date, true)} ${day(date)}`} onClose={onClose}>
      {d.shifts.length > 0 ? <div className="buttons" role="group" aria-label="Ready shifts">{d.shifts.map((s: Row) => { const on = f.slots.some((x: Row) => x.name === s.name); return <Button key={s.name} aria-pressed={on} disabled={!on && f.slots.length >= 2} onClick={() => set("slots")(on ? f.slots.filter((x: Row) => x.name !== s.name) : [...f.slots.filter((x: Row) => x.start && x.end), s])}>{s.name}, {slotText(s)}</Button>; })}</div>
        : <p className="muted small">Tip: make Ready shifts such as Morning and Evening, then one tap is enough.</p>}
      {f.slots.map((s: Row, i: number) => <div key={i} className="row two"><Text label="From" type="time" value={s.start} onChange={(v) => change(i, { start: v })} /><Text label="Until" type="time" value={s.end} onChange={(v) => change(i, { end: v })} hint={s.end && s.start && s.end <= s.start ? "The next day" : undefined} />
        <Button icon="close" aria-label="Remove this time" onClick={() => set("slots")(f.slots.filter((_: Row, j: number) => j !== i))} /></div>)}
      {f.slots.length < 2 && <button type="button" className="link-btn" onClick={() => set("slots")([...f.slots, { name: null, start: "", end: "" }])}>{f.slots.length ? "Add a second time on this day" : "Type free times"}</button>}
      <Text label="Note (optional)" value={f.note} onChange={set("note")} maxLength={80} placeholder="Closes the kitchen" />
      <Button kind="main" busy={!!busy} disabled={!ready} onClick={() => save({ slots: f.slots, note: f.note })}>Save</Button>
      <div className="buttons"><Button disabled={!!busy} onClick={() => save({ off: true, note: f.note })}>Day off</Button>{(c?.slots.length || c?.off) && <Button disabled={!!busy} onClick={() => save({ slots: [] })}>Empty this day</Button>}</div>
    </Dialog>
  );
}

function Shifts({ d, onClose }: { d: Row; onClose: () => void }) {
  const { act, busy } = useAct(), [rows, setRows] = useState<Row[]>(d.shifts.length ? d.shifts : [{ name: "Morning", start: "11:00", end: "17:00" }, { name: "Evening", start: "17:00", end: "01:00" }]);
  const change = (i: number, x: Row) => setRows(rows.map((s, j) => (j === i ? { ...s, ...x } : s)));
  return (
    <Dialog title="Ready shifts" onClose={onClose} wide>
      {!d.shifts.length && <Note>These are only examples. Type your own times, then save.</Note>}
      {rows.map((s, i) => <div key={i} className="row shift-row"><Text label="Name" value={s.name} onChange={(v) => change(i, { name: v })} maxLength={24} /><Text label="From" type="time" value={s.start} onChange={(v) => change(i, { start: v })} /><Text label="Until" type="time" value={s.end} onChange={(v) => change(i, { end: v })} />
        <Button icon="close" aria-label={`Remove ${s.name || "this shift"}`} onClick={() => setRows(rows.filter((_, j) => j !== i))} /></div>)}
      {rows.length < 8 && <Button icon="add" onClick={() => setRows([...rows, { name: "", start: "", end: "" }])}>Add a shift</Button>}
      <Button kind="main" busy={!!busy} disabled={rows.some((s) => s.name.trim().length < 2 || !s.start || !s.end)} onClick={async () => { if (await act("schedule.shifts", { shifts: rows })) onClose(); }}>Save shifts</Button>
    </Dialog>
  );
}

/** A person's own next days, on Home. */
export function MyDays({ days }: { days: Row[] }) {
  return <section className="card" aria-label="My schedule"><h3>My next days</h3><div className="my-days">{days.map((x, i) => <div key={i}><b>{weekday(x.date, true)}</b><span>{x.off ? <Pill>Off</Pill> : x.slots.map(slotText).join(", ")}</span><small className="muted">{[x.branch, x.note].filter(Boolean).join(", ")}</small></div>)}</div></section>;
}

function weekPage(d: Row, branch: string, title: string) {
  return `<!doctype html><meta charset="utf-8"><title>Schedule ${esc(title)}</title><style>@page{size:A4 landscape;margin:10mm}body{font:13px/1.4 sans-serif;color:#000}h1{font-size:20px;margin:0 0 10px}table{width:100%;border-collapse:collapse}th,td{border:1px solid #777;padding:6px;text-align:left;vertical-align:top}</style><h1>Urban Tandoor ${esc(branch)}, ${esc(title)}</h1><table><tr><th>Name</th>${d.dates.map((x: string) => `<th>${esc(weekday(x))} ${Number(x.slice(8))}</th>`).join("")}</tr>${d.rows.map((r: Row) => `<tr><td><b>${esc(r.name)}</b></td>${d.dates.map((x: string) => `<td>${r.days[x]?.off ? "Off" : (r.days[x]?.slots ?? []).map((s: Row) => esc(slotText(s))).join("<br>")}</td>`).join("")}</tr>`).join("")}</table>`;
}
