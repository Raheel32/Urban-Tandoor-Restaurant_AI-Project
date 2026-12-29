// Attendance: who works today, corrections, and the month (app/attendance.py). People check in themselves on Home.
import { useState } from "react";
import type { Row } from "../api";
import { download } from "../device";
import { clock, day, howLong, plural, weekday } from "../format";
import { useAct, useScreen } from "../state";
import { Button, Card, Dialog, Loaded, Note, Page, Pill, Select, Stat, Table, Tabs, Text, useForm } from "../ui";

const TONE: Row = { PRESENT: "ok", LATE: "warn", ABSENT: "bad", LEAVE: undefined };
const hours = (m: number) => (m ? howLong(m) : "–");
const times = (r: Row) => r.stays.map((s: Row) => `${clock(s.in)} to ${s.out ? clock(s.out) : r.forgot ? "?" : "now"}`).join(", ");

export function Attendance() {
  const [date, setDate] = useState(""), [show, setShow] = useState<"day" | "month">("day"), [edit, setEdit] = useState<Row | null>(null);
  const screen = useScreen("attendance", { date }, 60);
  const step = (d: Row, by: number) => setDate(new Date(Date.parse(`${d.date}T00:00:00Z`) + by * 86400e3).toISOString().slice(0, 10));
  return (
    <Loaded of={screen}>{(d) => {
      const count = (s: string) => d.rows.filter((r: Row) => r.status === s).length, open = d.rows.filter((r: Row) => r.forgot);
      const csv = () => download(`attendance-${d.month}.csv`, [["Name", "Present", "Late", "Absent", "On leave", "Hours", "Days without check-out"], ...d.months.map((m: Row) => [m.name, m.PRESENT, m.LATE, m.ABSENT, m.LEAVE, (m.minutes / 60).toFixed(2), m.forgot])]
        .map((r) => r.map((x: unknown) => `"${String(x).replace(/^([=+\-@])/, "'$1").replace(/"/g, '""')}"`).join(",")).join("\r\n"));
      return (
        <Page sub="Staff check in and out on their Home screen. Correct a day here when somebody forgot." actions={show === "month" && d.months.length > 0 && <Button icon="file" onClick={csv}>Download for Excel</Button>}>
          <div className="row"><Tabs label="Show" value={show} onChange={setShow} options={[["day", "Day"], ["month", "Month"]]} />
            <Button icon="back" aria-label="The day before" onClick={() => step(d, -1)} /><input type="date" aria-label="Day" style={{ width: "auto" }} value={d.date} max={d.today} onChange={(e) => setDate(e.target.value)} /><Button icon="arrow" aria-label="The day after" disabled={d.date >= d.today} onClick={() => step(d, 1)} /></div>
          {show === "day" ? <>
            <div className="grid four stats"><Stat label="Working now" value={d.rows.filter((r: Row) => r.working).length} /><Stat label="Present" value={count("PRESENT") + count("LATE")} note={count("LATE") ? `${count("LATE")} late` : undefined} /><Stat label="Absent" value={count("ABSENT")} /><Stat label="On leave" value={count("LEAVE")} /></div>
            {open.length > 0 && <Note tone="warn">No check-out: {open.map((r: Row) => r.name).join(", ")}. Type the right time, so the hours count.</Note>}
            <h2>{weekday(d.date, true)}, {day(d.date)}</h2>
            <Table rows={d.rows} empty="Nobody works at this branch yet." columns={[{ key: "name", label: "Name", show: (r) => <>{r.name}{r.role && <small className="muted"><br />{r.role}</small>}</> },
              { key: "status", label: "Status", show: (r) => <span className="row">{r.status ? <Pill tone={TONE[r.status]}>{d.statuses[r.status]}</Pill> : <span className="muted">Nothing yet</span>}{r.working && <Pill tone="ok">Working</Pill>}</span> },
              { key: "stays", label: "In and out", show: (r) => <>{times(r) || "–"}{r.note && <small className="muted"><br />{r.note}</small>}</> }, { key: "minutes", label: "Hours", right: true, show: (r) => hours(r.minutes) },
              { key: "do", label: "", right: true, show: (r) => <Button aria-label={`Correct ${r.name}`} onClick={() => setEdit(r)}>Correct</Button> }]} /></>
            : <><h2>{new Date(`${d.month}-15T00:00:00Z`).toLocaleDateString("en-GB", { month: "long", year: "numeric", timeZone: "UTC" })}</h2>
              <Table rows={d.months} empty="Nothing in this month." columns={[{ key: "name", label: "Name", show: (m) => <>{m.name}{m.forgot > 0 && <small className="bad-text"><br />{plural(m.forgot, "day")} without check-out</small>}</> }, { key: "PRESENT", label: "Present", right: true }, { key: "LATE", label: "Late", right: true }, { key: "ABSENT", label: "Absent", right: true }, { key: "LEAVE", label: "On leave", right: true }, { key: "minutes", label: "Hours", right: true, show: (m) => hours(m.minutes) }]} /></>}
          {edit && <Correct key={edit.username} r={edit} d={d} onClose={() => setEdit(null)} />}
        </Page>);
    }}</Loaded>
  );
}

function Correct({ r, d, onClose }: { r: Row; d: Row; onClose: () => void }) {
  const { act, busy } = useAct(), [f, set] = useForm<Row>({ status: r.status ?? "PRESENT", note: r.note ?? "", stays: r.stays.length ? r.stays.map((s: Row) => ({ in: clock(s.in), out: clock(s.out) })) : [{ in: "", out: "" }] });
  const works = ["PRESENT", "LATE"].includes(f.status), change = (i: number, x: Row) => set("stays")(f.stays.map((s: Row, j: number) => (j === i ? { ...s, ...x } : s)));
  return (
    <Dialog title={`${r.name}, ${day(d.date)}`} onClose={onClose}>
      <Select label="Status" value={f.status} onChange={set("status")} options={Object.entries(d.statuses) as [string, string][]} />
      {works && <Card className="soft">{f.stays.map((s: Row, i: number) => <div key={i} className="row two"><Text label="In" type="time" value={s.in} onChange={(v) => change(i, { in: v })} /><Text label="Out" type="time" value={s.out} onChange={(v) => change(i, { out: v })} hint={s.out && s.in && s.out <= s.in ? "The next day" : undefined} /></div>)}
        {f.stays.length < 6 && <button type="button" className="link-btn" onClick={() => set("stays")([...f.stays, { in: "", out: "" }])}>They left and came back: add another time</button>}</Card>}
      <Text label="Note (optional)" value={f.note} onChange={set("note")} maxLength={120} placeholder="Forgot to check out" />
      <p className="muted small">Activity keeps who changed it, with the old and the new times.</p>
      <div className="buttons"><Button onClick={onClose}>Cancel</Button><Button kind="main" busy={!!busy} onClick={async () => { if (await act("attendance.correct", { username: r.username, date: d.date, version: r.version, status: f.status, note: f.note, stays: works ? f.stays.filter((s: Row) => s.in || s.out) : [] })) onClose(); }}>Save</Button></div>
    </Dialog>
  );
}
