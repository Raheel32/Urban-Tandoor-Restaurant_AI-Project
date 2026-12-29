// The search window of the top bar: an order of any day at this branch.
import { useState } from "react";
import type { Row } from "../api";
import { day, pkr, plural } from "../format";
import { useScreen, useShared } from "../state";
import { Button, Dialog, Loaded, Pill, Search, useSlow } from "../ui";
import { OrderCard, STATUS_TONE, TYPE, typeOf } from "./orders";

const BILL: Row = { PAID: ["ok", "Paid"], VOID: ["bad", "Void"], PARTIALLY_PAID: ["warn", "Part paid"], UNPAID: ["warn", "To pay"] };

export function FindOrder({ onClose }: { onClose: () => void }) {
  const { branch, go } = useShared(), [text, setText] = useState(""), [open, setOpen] = useState<Row | null>(null), screen = useScreen("search", { q: useSlow(text.trim()) });
  if (open) return <Dialog key="one" title={open.no} onClose={onClose}><Button icon="back" onClick={() => setOpen(null)}>Back to the results</Button><p className="muted small">{day(open.date ?? open.created_at)}</p><OrderCard o={open} top={<Pill tone={STATUS_TONE[open.status]}>{open.status_text}</Pill>} /></Dialog>;
  return (
    <Dialog key="all" title="Find an order or a bill" onClose={onClose}>
      <div className="search-box"><Search value={text} onChange={setText} placeholder="Order or bill number, name or phone" /></div>
      {!text.trim() ? <p className="muted">Every day at {branch.name}, not only today. The last digits of the number are enough. For a bill only, type BILL and the number.</p>
        : <Loaded of={screen}>{(d) => (d.short ? <p className="muted">Type a little more.</p> : !d.rows.length && !d.bills.length ? <p className="muted">Nothing found at {branch.name}.</p> : <>
          {d.bills.length > 0 && <><h3>Bills</h3><div className="list">{d.bills.map((b: Row) => <button key={b.bill_no} type="button" className="list-row" onClick={() => { onClose(); go(`bills/${b.bill_no}`); }}><span><b>{b.customer}</b><br /><small className="muted">{b.bill_no} · {day(b.date)}{b.table_nos ? ` · Table ${b.table_nos.join(", ")}` : ""}</small></span><span className="right">{pkr(b.total)}<br /><Pill tone={BILL[b.status]?.[0]}>{BILL[b.status]?.[1]}</Pill></span></button>)}</div></>}
          {d.rows.length > 0 && <>{d.bills.length > 0 && <h3>Orders</h3>}
          <p className="muted small" role="status">{d.rows.length === 30 ? "The newest 30 orders" : plural(d.rows.length, "order")}</p>
          <div className="list">{d.rows.map((o: Row) => <button key={o.no} type="button" className="list-row" onClick={() => setOpen(o)}><span><b>{o.customer}</b><br /><small className="muted">{o.no} · {day(o.date ?? o.created_at)} · {TYPE[typeOf(o)]?.[0]}</small></span><span className="right">{pkr(o.total)}<br /><Pill tone={STATUS_TONE[o.status]}>{o.status_text}</Pill></span></button>)}</div></>}</>)}</Loaded>}
    </Dialog>
  );
}
