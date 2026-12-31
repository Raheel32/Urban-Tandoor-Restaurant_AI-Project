// Supplier payments: what this branch still owes (app/suppliers.py).
import { useState } from "react";
import type { Row } from "../api";
import { day, pkr, plural } from "../format";
import { useAct, useScreen } from "../state";
import { Button, Card, Dialog, Empty, Loaded, Note, Num, Page, Pill, Select, Stat, Table, Tabs, Text, useForm } from "../ui";
import { PaidFrom } from "./books";

const terms = (n: number | null) => (n === null ? "Days to pay not set" : n ? `Pay within ${plural(n, "day")}` : "Cash on delivery");

export function Suppliers() {
  const screen = useScreen("suppliers"), [show, setShow] = useState<"open" | "all">("open"), [open, setOpen] = useState<[string, string] | null>(null);
  return (
    <Loaded of={screen}>{(d) => {
      const owing = d.rows.filter((r: Row) => r.owed > 0), rows = show === "open" ? owing : d.rows, r = d.rows.find((x: Row) => x.id === open?.[1]), close = () => setOpen(null);
      return (
        <Page sub="Every delivery you book in Purchasing is added here. A payment always pays the oldest delivery first.">
          <div className="grid four stats"><Stat label="You owe" value={pkr(d.owed)} note={plural(owing.length, "supplier")} /><Stat label="Late" tone={d.late > 0 ? "bad" : undefined} value={pkr(d.late)} /><Stat label="Paid this month" value={pkr(d.paid_this_month)} /></div>
          {d.unknown.length > 0 && <Note tone="warn"><b>{plural(d.unknown.length, "delivery", "deliveries")} without a supplier.</b> Choose who brought it, or it will not be counted.
            {d.unknown.map((u: Row) => <Unknown key={u.no} u={u} d={d} />)}</Note>}
          <Tabs label="Show" value={show} onChange={setShow} options={[["open", "To pay", owing.length], ["all", "All suppliers", d.rows.length]]} />
          {!rows.length && <Empty title={d.rows.length ? "Everything is paid" : "No suppliers yet"} icon="check">{d.rows.length ? "New deliveries appear here by themselves." : "Suppliers come from your data files."}</Empty>}
          <div className="grid two">{rows.map((s: Row) => (
            <Card key={s.id} className="stack"><div className="row between"><div><h2>{s.name}</h2><p className="muted small">{terms(s.days)}</p></div>{s.late > 0 ? <Pill tone="bad">{pkr(s.late)} late</Pill> : s.owed > 0 && s.next_due ? <Pill tone="warn">Pay by {day(s.next_due)}</Pill> : null}</div>
              <strong className="stat-n">{pkr(s.owed)}</strong>
              {s.extra > 0 && <p className="muted small">Paid {pkr(s.extra)} more than was owed. It counts for the next delivery.</p>}
              <div className="buttons">{s.owed > 0 && <Button kind="main" onClick={() => setOpen(["add", s.id])}>Write down a payment</Button>}<Button onClick={() => setOpen(["see", s.id])}>Details</Button></div></Card>))}</div>
          {open?.[0] === "add" && r && <Add s={r} d={d} onClose={close} />}
          {open?.[0] === "see" && r && <Details s={r} d={d} onClose={close} onAdd={() => setOpen(["add", r.id])} />}
        </Page>);
    }}</Loaded>
  );
}

function Unknown({ u, d }: { u: Row; d: Row }) {
  const { act, busy } = useAct(), [who, setWho] = useState("");
  return <div className="row" style={{ alignItems: "end", marginTop: 8 }}><Select label={`${u.no}, ${day(u.date)}, ${pkr(u.value)}`} value={who} onChange={setWho} options={[["", "Choose the supplier"], ...d.rows.map((s: Row) => [s.id, s.name] as [string, string])]} />
    <Button busy={!!busy} disabled={!who} onClick={() => act("supplier.assign", { delivery_no: u.no, supplier_id: who })}>Save</Button></div>;
}

function Add({ s, d, onClose }: { s: Row; d: Row; onClose: () => void }) {
  const { act, busy } = useAct(), [key] = useState(() => Math.random().toString(36).slice(2));
  const [f, set] = useForm<Row>({ kind: s.owed > 0 ? "pay" : "charge", amount: s.owed || "", date: d.today, paid_from: "bank", note: "", manager: "", manager_pin: "" });
  const pay = f.kind === "pay";
  return (
    <Dialog title={s.name} onClose={onClose}>
      <Tabs label="What is it?" value={f.kind} onChange={(k) => { set("kind")(k); set("amount")(k === "pay" ? s.owed : ""); }} options={Object.entries(d.kinds) as [string, string][]} />
      <p className="muted small">{({ pay: `You owe ${pkr(s.owed)}.`, credit: "You returned something, got a discount, or paid it before you used this app.", charge: "An old debt from before the app, or transport the supplier adds." } as Row)[f.kind]}</p>
      <Num label="Amount in PKR" value={f.amount} onChange={set("amount")} />
      <Text label="Date" type="date" max={d.today} value={f.date} onChange={set("date")} />
      {pay && <PaidFrom d={d} f={f} set={set} />}
      <Text label={pay ? "Note (optional)" : "Why?"} value={f.note} onChange={set("note")} maxLength={200} placeholder={pay ? "Transfer number, invoice number" : "5 kg returned"} />
      <p className="muted small">The app only writes it down. Pay the supplier yourself.</p>
      <Button kind="main" busy={!!busy} disabled={!(Number(f.amount) > 0) || (!pay && f.note.trim().length < 3) || (pay && f.paid_from === "drawer" && !d.day_open)}
        onClick={async () => { if (await act("supplier.add", { ...f, supplier_id: s.id, key })) onClose(); else set("manager_pin")(""); }}>Save</Button>
    </Dialog>
  );
}

function Details({ s, d, onClose, onAdd }: { s: Row; d: Row; onClose: () => void; onAdd: () => void }) {
  const { act, busy } = useAct(), [days, setDays] = useState(s.days === null ? "" : String(s.days)), [gone, setGone] = useState<Row | null>(null), [why, setWhy] = useState("");
  if (gone) return (
    <Dialog title={`Cancel ${gone.kind_text.toLowerCase()} of ${pkr(gone.amount)}?`} onClose={() => setGone(null)}>
      <p>It stays in the list, crossed out.{gone.paid_from === "drawer" && " The money goes back into the drawer as cash in."}</p><Text label="Why?" value={why} onChange={setWhy} maxLength={120} placeholder="Typed twice" />
      <div className="buttons"><Button onClick={() => setGone(null)}>Keep it</Button><Button kind="danger" busy={!!busy} disabled={why.trim().length < 3} onClick={async () => { if (await act("supplier.cancel", { entry_no: gone.entry_no, reason: why })) { setGone(null); setWhy(""); } }}>Cancel this entry</Button></div>
    </Dialog>);
  return (
    <Dialog title={s.name} onClose={onClose} wide>
      <div className="row" style={{ alignItems: "end" }}><Num label="Days to pay (0 = cash on delivery)" step={1} max={180} value={days} onChange={setDays} /><Button busy={!!busy} disabled={days === "" || Number(days) === s.days} onClick={() => act("supplier.days", { supplier_id: s.id, days })}>Save</Button></div>
      <h3>Not paid yet: {pkr(s.owed)}</h3>
      <Table rows={s.open} empty="Everything is paid." columns={[{ key: "what", label: "For", show: (o) => <>{o.what}<br /><small className="muted">{o.no}</small></> }, { key: "date", label: "Date", show: (o) => day(o.date) },
        { key: "due", label: "Pay by", show: (o) => (o.due ? <>{day(o.due)}{o.late && <> <Pill tone="bad">Late</Pill></>}</> : "–") }, { key: "left", label: "Left", right: true, show: (o) => <>{pkr(o.left)}{o.left < o.amount && <><br /><small className="muted">of {pkr(o.amount)}</small></>}</> }]} />
      <div className="row between"><h3>Written down</h3><Button icon="add" onClick={onAdd}>Add</Button></div>
      <Table rows={s.entries} empty="No payments yet." columns={[{ key: "date", label: "Date", show: (e) => day(e.date) }, { key: "kind_text", label: "What", show: (e) => <>{e.kind_text}{e.paid_from && `, ${d.paid_from[e.paid_from].toLowerCase()}`}{e.note && <><br /><small className="muted">{e.note}</small></>}</> },
        { key: "amount", label: "Amount", right: true, show: (e) => (e.status === "ACTIVE" ? pkr(e.amount) : <><s>{pkr(e.amount)}</s><br /><small className="bad-text">{e.cancelled?.reason}</small></>) },
        { key: "do", label: "", right: true, show: (e) => e.status === "ACTIVE" && <Button aria-label={`Cancel ${e.entry_no}`} onClick={() => setGone(e)}>Cancel</Button> }]} />
    </Dialog>
  );
}
