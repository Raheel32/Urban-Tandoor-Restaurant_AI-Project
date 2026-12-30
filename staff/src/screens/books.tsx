// The restaurant's own money: expenses, salaries, profit, promo codes and the tax practice mode.
import { useState } from "react";
import type { Row } from "../api";
import { printPage } from "../device";
import { day, howLong, num, pkr, plural, today } from "../format";
import { useAct, useMay, useScreen, useShared } from "../state";
import { Approval, Area, Bars, Button, Card, Check, Dialog, Empty, Loaded, Many, More, Note, Num, Page, Pill, Select, Share, Shares, Stat, Table, Tabs, Text, Toggle, useForm } from "../ui";

const monthName = (m: string, short = false) => new Date(`${m}-15T00:00:00Z`).toLocaleDateString("en-GB", { month: short ? "short" : "long", year: short ? undefined : "numeric", timeZone: "UTC" });
const nextMonth = (m: string, by: number) => { const [y, n] = m.split("-").map(Number); return new Date(Date.UTC(y, n - 1 + by, 15)).toISOString().slice(0, 7); };
/** 1200.5 -> 1200.5, "" -> 0: what the server would read */
const n = (v: unknown) => Number(v) || 0;

export function Month({ value, onChange }: { value: string; onChange: (m: string) => void }) {
  return <div className="row"><Button icon="back" aria-label="The month before" onClick={() => onChange(nextMonth(value, -1))} /><h2 style={{ minWidth: "9em", textAlign: "center" }}>{monthName(value)}</h2>
    <Button icon="arrow" aria-label="The month after" disabled={value >= today().slice(0, 7)} onClick={() => onChange(nextMonth(value, 1))} /></div>;
}

/** "How was it paid?" with the manager's approval when cash leaves the drawer. */
export function PaidFrom({ d, f, set, label = "How was it paid?" }: { d: Row; f: Row; set: (key: any) => (v: any) => void; label?: string }) {
  return <><Select label={label} value={f.paid_from} onChange={set("paid_from")} options={Object.entries(d.paid_from) as [string, string][]} />
    {f.paid_from === "drawer" && (d.day_open ? <><p className="muted small">A cash out is written in today's day close by itself.</p><Approval permission="cash_out.approve" f={f} set={set} /></> : <Note tone="warn">Start the day first: cash can only leave a drawer that is open.</Note>)}</>;
}

// ---------------------------------------------------------------- expenses
export function Expenses() {
  const [month, setMonth] = useState(today().slice(0, 7)), [add, setAdd] = useState<Row | null>(null), [gone, setGone] = useState<Row | null>(null);
  const screen = useScreen("expenses", { month });
  return (
    <Loaded of={screen}>{(d) => (
      <Page sub="Rent, electricity, repairs. Ingredients belong in Purchasing and salaries in Salaries, so nothing counts twice." actions={<Button kind="main" icon="add" onClick={() => setAdd({})}>New expense</Button>}>
        <Month value={month} onChange={setMonth} />
        {d.not_yet.length > 0 && <Note tone="warn">You pay these every month, but they are not here yet:
          <div className="buttons">{d.not_yet.map((e: Row, i: number) => <Button key={i} onClick={() => setAdd(e)}>{e.category}{e.payee && `, ${e.payee}`} (last month {pkr(e.amount)})</Button>)}</div></Note>}
        <div className="grid two"><Stat label={`Spent in ${monthName(month)}`} value={pkr(d.total)} />
          <Card><h2>What it was for</h2>{d.by_category.length ? <Shares>{d.by_category.map((c: Row, i: number) => <Share key={c.category} name={c.category} value={pkr(c.amount)} part={c.amount / d.by_category[0].amount} n={i} />)}</Shares> : <p className="muted">Nothing yet.</p>}</Card></div>
        <Table rows={d.rows} empty="No expenses in this month." columns={[{ key: "date", label: "Date", show: (e) => day(e.date) },
          { key: "category", label: "For", show: (e) => <><b>{e.category}</b>{e.monthly && <> <Pill>Every month</Pill></>}{(e.payee || e.note) && <small className="muted"><br />{[e.payee, e.note].filter(Boolean).join(" · ")}</small>}</> },
          { key: "paid_from", label: "Paid from", show: (e) => d.paid_from[e.paid_from] }, { key: "by", label: "By" },
          { key: "amount", label: "Amount", right: true, show: (e) => (e.status === "ACTIVE" ? pkr(e.amount) : <><s>{pkr(e.amount)}</s><br /><small className="bad-text">Cancelled: {e.cancelled?.reason}</small></>) },
          { key: "do", label: "", right: true, show: (e) => e.status === "ACTIVE" && <Button aria-label={`Cancel ${e.category}`} onClick={() => setGone(e)}>Cancel</Button> }]} />
        {add && <NewExpense e={add} d={d} month={month} onClose={() => setAdd(null)} />}
        {gone && <WithReason title={`Cancel ${gone.category}, ${pkr(gone.amount)}?`} button="Cancel this expense" onClose={() => setGone(null)} name="expense.cancel" body={{ expense_no: gone.expense_no }}>
          <p>It stays in the list, crossed out.{gone.paid_from === "drawer" && " The money goes back into the drawer as cash in."}</p></WithReason>}
      </Page>)}</Loaded>
  );
}

function NewExpense({ e, d, month, onClose }: { e: Row; d: Row; month: string; onClose: () => void }) {
  const { act, busy } = useAct(), [key] = useState(() => Math.random().toString(36).slice(2)), now = month === d.today.slice(0, 7);
  const [f, set] = useForm<Row>({ category: e.category ?? "", amount: e.amount ?? "", date: now ? d.today : `${month}-01`, paid_from: e.paid_from ?? "bank", payee: e.payee ?? "", note: "", monthly: !!e.category, manager: "", manager_pin: "" });
  return (
    <Dialog title="New expense" onClose={onClose}>
      <Select label="What was it for?" value={f.category} onChange={set("category")} options={[["", "Choose"], ...d.categories.map((c: string) => [c, c] as [string, string])]} />
      <Num label="Amount in PKR" value={f.amount} onChange={set("amount")} />
      <Text label="Date" type="date" max={d.today} value={f.date} onChange={set("date")} />
      <PaidFrom d={d} f={f} set={set} />
      <Text label="Paid to (optional)" value={f.payee} onChange={set("payee")} maxLength={60} placeholder="K-Electric" />
      <Text label="Note (optional)" value={f.note} onChange={set("note")} maxLength={120} />
      <Check label="This comes every month. Remind me next month." on={f.monthly} onChange={set("monthly")} />
      <Button kind="main" busy={!!busy} disabled={!f.category || !n(f.amount) || !f.date || (f.paid_from === "drawer" && !d.day_open)} onClick={async () => { if (await act("expense.add", { ...f, key })) onClose(); else set("manager_pin")(""); }}>Save expense</Button>
    </Dialog>
  );
}

function WithReason({ title, button, name, body, children, onClose }: { title: string; button: string; name: "expense.cancel" | "salary.cancel"; body: Row; children: React.ReactNode; onClose: () => void }) {
  const { act, busy } = useAct(), [reason, setReason] = useState("");
  const send = () => (name === "expense.cancel" ? act("expense.cancel", { ...body, reason }) : act("salary.cancel", { ...body, reason }));
  return <Dialog title={title} onClose={onClose}>{children}<Text label="Why?" value={reason} onChange={setReason} maxLength={120} placeholder="Typed twice" />
    <div className="buttons"><Button onClick={onClose}>Keep it</Button><Button kind="danger" busy={!!busy} disabled={reason.trim().length < 3} onClick={async () => { if (await send()) onClose(); }}>{button}</Button></div></Dialog>;
}

// ---------------------------------------------------------------- salaries
const payText = (p: Row | null) => (p ? `${pkr(p.amount)} ${p.kind === "monthly" ? "a month" : "an hour"}` : "Not set");

export function Salaries() {
  const [month, setMonth] = useState(today().slice(0, 7)), [open, setOpen] = useState<[string, Row] | null>(null);
  const screen = useScreen("salaries", { month }), close = () => setOpen(null), kind = open?.[0], r = open?.[1];
  return (
    <Loaded of={screen}>{(d) => (
      <Page sub="Only people with the salary permission see this. Hours and absent days come from Attendance.">
        <Month value={month} onChange={setMonth} />
        <div className="grid two"><Stat label="Paid" value={pkr(d.paid)} note={d.ended ? undefined : "This month is not over yet"} /><Stat label="Still to pay" value={d.waiting} note={plural(d.waiting, "person", "people")} /></div>
        {!d.rows.length && <Empty title="Nobody works at this branch yet">Add people under Admin, Staff and PINs.</Empty>}
        <div className="grid two">{d.rows.map((p: Row) => { const s = p.slip, left = p.gross - p.advance; return (
          <Card key={p.username} className="stack">
            <div className="row between"><div><h2>{p.name}</h2><p className="muted small">{payText(s?.pay ?? p.pay)}</p></div><div className="row">{s ? <Pill tone="ok">Paid</Pill> : p.pay ? <Pill tone="warn">To pay</Pill> : <Pill>Pay not set</Pill>}
              <More label={`More for ${p.name}`} items={[["Change the pay", () => setOpen(["pay", p])], !!s && ["Cancel this payment", () => setOpen(["cancel", p])]]} /></div></div>
            <p className="muted small">{[plural((s ?? p).worked_days, "day") + " worked", (s ?? p).minutes > 0 && howLong((s ?? p).minutes), (s ?? p).absent > 0 && `${(s ?? p).absent} absent`, (s ?? p).leave > 0 && `${(s ?? p).leave} on leave`].filter(Boolean).join(" · ")}</p>
            {p.forgot > 0 && !s && <Note tone="warn">{plural(p.forgot, "day")} without check-out: those hours do not count yet. Correct them in Attendance.</Note>}
            {p.pay || s ? <Sums p={s ?? p} remove={!s} /> : <p className="muted">Type what this person gets, then the app works out the month.</p>}
            {(s || p.pay) && <div className="total big"><b>{s ? "Paid" : "To pay"}</b><strong>{pkr(s ? s.net : left)}</strong></div>}
            {!s && p.suggested_absent > 0 && <p className="muted small">Before a decision about {plural(p.absent, "absent day")} (up to {pkr(p.suggested_absent)}).</p>}
            <div className="buttons">{s ? <Button icon="print" onClick={() => printPage(slipPage(p, month, d.paid_from))}>Print the slip</Button>
              : !p.pay ? <Button kind="main" onClick={() => setOpen(["pay", p])}>Set the pay</Button>
                : <><Button icon="add" onClick={() => setOpen(["entry", p])}>Advance, bonus</Button><Button kind="main" onClick={() => setOpen(["payout", p])}>Pay the salary</Button></>}</div>
          </Card>); })}</div>
        {kind === "pay" && r && <SetPay p={r} onClose={close} />}
        {kind === "entry" && r && <Entry p={r} d={d} month={month} onClose={close} />}
        {kind === "payout" && r && <PayOut p={r} d={d} month={month} onClose={close} />}
        {kind === "cancel" && r && <WithReason title={`Cancel the payment to ${r.name}?`} button="Cancel the payment" name="salary.cancel" body={{ username: r.username, month }} onClose={close}><p>{pkr(r.slip.net)} for {monthName(month)} counts as not paid again.{r.slip.paid_from === "drawer" && " The cash goes back into the drawer."}</p></WithReason>}
      </Page>)}</Loaded>
  );
}

function Sums({ p, remove }: { p: Row; remove?: boolean }) {
  const { act, busy } = useAct(), line = (label: string, v: number, minus = false) => (v ? <div className="total"><span className="muted">{label}</span><span>{minus && "− "}{pkr(v)}</span></div> : null);
  return <div>{line("Salary", p.base)}{line("Absent days", p.absent_deduction, true)}
    {p.entries.map((e: Row) => <div className="total" key={e.id}><span className="muted">{({ advance: "Advance", bonus: "Bonus", deduction: "Deduction" } as Row)[e.kind]}{e.note && ` (${e.note})`}{remove && <> <button type="button" className="link-btn" disabled={!!busy} aria-label={`Remove this ${e.kind}`} onClick={() => act("salary.entry", { remove: e.id })}>Remove</button></>}</span><span>{e.kind !== "bonus" && "− "}{pkr(e.amount)}</span></div>)}</div>;
}

function SetPay({ p, onClose }: { p: Row; onClose: () => void }) {
  const { act, busy } = useAct(), [f, set] = useForm<Row>({ kind: p.pay?.kind ?? "monthly", amount: p.pay?.amount ?? "" });
  return <Dialog title={`Pay of ${p.name}`} onClose={onClose}>
    <Tabs label="How are they paid?" value={f.kind} onChange={set("kind")} options={[["monthly", "Every month"], ["hourly", "By the hour"]]} />
    <Num label={f.kind === "monthly" ? "PKR a month" : "PKR an hour"} value={f.amount} onChange={set("amount")} />
    <p className="muted small">{f.kind === "monthly" ? "One absent day is one thirtieth of the salary. You decide every month if it is taken off." : "Hours come from check-in and check-out."}</p>
    <Button kind="main" busy={!!busy} disabled={!n(f.amount)} onClick={async () => { if (await act("salary.set", { username: p.username, ...f })) onClose(); }}>Save</Button></Dialog>;
}

function Entry({ p, d, month, onClose }: { p: Row; d: Row; month: string; onClose: () => void }) {
  const { act, busy } = useAct(), [f, set] = useForm<Row>({ kind: "advance", amount: "", note: "", paid_from: "bank", manager: "", manager_pin: "" });
  return <Dialog title={`${p.name}, ${monthName(month)}`} onClose={onClose}>
    <Tabs label="What is it?" value={f.kind} onChange={set("kind")} options={Object.entries(d.kinds) as [string, string][]} />
    <p className="muted small">{({ advance: "Money given now. It comes off this month's salary.", bonus: "Extra money on top of the salary.", deduction: "Taken off the salary. The reason is printed on the slip." } as Row)[f.kind]}</p>
    <Num label="Amount in PKR" value={f.amount} onChange={set("amount")} />
    <Text label={f.kind === "deduction" ? "Why?" : "Note (optional)"} value={f.note} onChange={set("note")} maxLength={120} />
    {f.kind === "advance" && <PaidFrom d={d} f={f} set={set} />}
    <Button kind="main" busy={!!busy} disabled={!n(f.amount) || (f.kind === "deduction" && f.note.trim().length < 3) || (f.kind === "advance" && f.paid_from === "drawer" && !d.day_open)} onClick={async () => { if (await act("salary.entry", { username: p.username, month, ...f })) onClose(); else set("manager_pin")(""); }}>Save</Button></Dialog>;
}

function PayOut({ p, d, month, onClose }: { p: Row; d: Row; month: string; onClose: () => void }) {
  const { act, busy } = useAct(), [f, set] = useForm<Row>({ off: 0, paid_from: "bank", note: "", manager: "", manager_pin: "" });
  const net = Math.round((p.gross - n(f.off) - p.advance) * 100) / 100;
  return <Dialog title={`Pay ${p.name}`} onClose={onClose}>
    {!d.ended && <Note tone="warn">{monthName(month)} is not over yet. Pay now only if this person is leaving or gets the full month anyway.</Note>}
    <Sums p={p} />
    {p.absent > 0 && p.pay.kind === "monthly" && <><Num label={`Take off for ${plural(p.absent, "absent day")}`} value={f.off} onChange={set("off")} hint={`The app suggests ${pkr(p.suggested_absent)}. You decide: 0 means nothing is taken off.`} />
      <Button onClick={() => set("off")(p.suggested_absent)}>Use {pkr(p.suggested_absent)}</Button></>}
    <div className="total big"><b>To pay</b><strong>{pkr(net)}</strong></div>
    <PaidFrom d={d} f={f} set={set} label="How do you pay?" /><Text label="Note (optional)" value={f.note} onChange={set("note")} maxLength={120} />
    <p className="muted small">The app only writes it down. Hand over the cash or make the bank transfer yourself.</p>
    <Button kind="main" busy={!!busy} disabled={net < 0 || (f.paid_from === "drawer" && !d.day_open)} onClick={async () => { if (await act("salary.pay", { username: p.username, month, absent_deduction: n(f.off), expected: net, ...f })) onClose(); else set("manager_pin")(""); }}>Write down as paid: {pkr(net)}</Button></Dialog>;
}

export const esc = (t: unknown) => String(t ?? "").replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
function slipPage(p: Row, month: string, from: Row) {
  const s = p.slip, line = (a: string, b: string) => `<tr><td>${esc(a)}</td><td>${esc(b)}</td></tr>`;
  const words: Row = { advance: "Advance", bonus: "Bonus", deduction: "Deduction" };
  return `<!doctype html><meta charset="utf-8"><title>Salary ${esc(p.name)} ${month}</title><style>body{font:14px/1.5 sans-serif;max-width:480px;margin:24px auto;color:#000}table{width:100%;border-collapse:collapse}td{padding:4px 0;border-bottom:1px solid #ccc}td:last-child{text-align:right}h1{font-size:20px;margin:0}.sum td{font-weight:700;font-size:17px;border-bottom:2px solid #000}.sign{margin-top:56px;border-top:1px solid #000;width:220px;padding-top:4px}</style>
<h1>Urban Tandoor</h1><p>Salary slip, ${esc(monthName(month))}<br><b>${esc(p.name)}</b></p><table>${line(payText(s.pay), "")}${s.worked_days ? line("Days worked", num(s.worked_days)) : ""}${s.pay.kind === "hourly" ? line("Hours", howLong(s.minutes)) : ""}${s.absent ? line("Days absent", num(s.absent)) : ""}${s.leave ? line("Days on leave", num(s.leave)) : ""}${line("Salary", pkr(s.base))}${s.absent_deduction ? line("Taken off for absent days", `- ${pkr(s.absent_deduction)}`) : ""}${s.entries.map((e: Row) => line(`${words[e.kind]}${e.note ? ` (${e.note})` : ""}`, `${e.kind === "bonus" ? "" : "- "}${pkr(e.amount)}`)).join("")}<tr class="sum"><td>Paid</td><td>${esc(pkr(s.net))}</td></tr>${line("Paid from", from[s.paid_from])}${line("Date", day(s.at))}</table>${s.note ? `<p>${esc(s.note)}</p>` : ""}<div class="sign">Received by</div>`;
}

// ---------------------------------------------------------------- profit
/** Whole rupees: this is an overview. */
const rs = (v: number) => pkr(Math.round(v));

export function Profit() {
  const { branch } = useShared(), [month, setMonth] = useState(today().slice(0, 7)), [scope, setScope] = useState("this");
  const screen = useScreen("profit", { month, all: scope === "all" ? 1 : "" });
  return (
    <Loaded of={screen}>{(d) => { const good = d.profit >= 0, any = d.sales || d.expenses_total || d.salaries;
      const line = (label: string, v: number, note?: string) => <div className="total"><span>{label}{note && <small className="muted"><br />{note}</small>}</span><span>{v ? `− ${rs(v)}` : rs(0)}</span></div>;
      return (
        <Page sub="What is left of the sales after the food, the bills and the salaries. A guide for you, not a tax account.">
          <div className="filters"><Month value={month} onChange={setMonth} />{d.all_branches && <Tabs label="Branches" value={scope} onChange={setScope} options={[["this", branch.name], ["all", "All branches"]]} />}</div>
          {!any && <Empty title="Nothing in this month">No sales, expenses or salaries are written down.</Empty>}
          {!!any && <div className="grid two">
            <Card className="stack"><p className="muted">{good ? "Profit" : "Loss"}{!d.ended && ", so far"}</p><strong className={good ? "ok-text" : "bad-text"} style={{ fontSize: 32 }}>{rs(Math.abs(d.profit))}</strong>
              {d.sales > 0 && <p className="muted">{good ? `Out of every PKR 100 you sell, PKR ${num(Math.round(d.percent))} is left.` : "You spent more than you sold."}</p>}
              <hr /><div className="total"><b>Sales</b><b>{rs(d.sales)}</b></div>{d.tax > 0 && <p className="muted small">Without {rs(d.tax)} tax, which is not yours.</p>}
              {line("Ingredients used", d.food, "From the recipes of the dishes that were completed")}{line("Wasted food", d.waste)}{line("Salaries", d.salaries, plural(d.people, "person", "people") + " paid")}
              {d.expenses.map((e: Row) => <div key={e.category}>{line(e.category, e.amount)}</div>)}
              <div className="total big"><b>{good ? "Left" : "Missing"}</b><strong>{rs(Math.abs(d.profit))}</strong></div></Card>
            <div className="stack">{d.missing.length > 0 && <Note tone="warn"><b>This number may be too good. Not counted yet:</b><ul>{d.missing.map((m: string) => <li key={m}>{m}</li>)}</ul></Note>}
              <Card><h2>Last six months</h2><Table rows={d.months.filter((m: Row) => m.sales || m.expenses_total || m.salaries).reverse()} empty="Nothing yet." columns={[{ key: "month", label: "Month", show: (m) => monthName(m.month) }, { key: "sales", label: "Sales", right: true, show: (m) => num(Math.round(m.sales)) },
                { key: "profit", label: "Left", right: true, show: (m) => <b className={m.profit >= 0 ? "ok-text" : "bad-text"}>{m.profit < 0 && "− "}{num(Math.round(Math.abs(m.profit)))}</b> }]} />
                {d.months.filter((m: Row) => m.sales).length > 1 && <><h3>Sales in PKR</h3><Bars money label="Sales per month" rows={d.months.map((m: Row) => [monthName(m.month, true), Math.round(m.sales)])} /></>}</Card></div>
          </div>}
        </Page>); }}</Loaded>
  );
}

// ---------------------------------------------------------------- promo codes
export function Promos() {
  const screen = useScreen("promos"), [edit, setEdit] = useState<Row | null>(null);
  return (
    <Loaded of={screen}>{(d) => (
      <Page sub="Customers type the code in the ordering app. Staff can type it on a bill." actions={<Button kind="main" icon="add" onClick={() => setEdit({})}>New code</Button>}>
        {!d.rows.length && <Empty title="No promo codes yet" icon="gift">Make a code such as EID10, then share it on a flyer, Instagram or WhatsApp.</Empty>}
        <div className="grid two">{d.rows.map((c: Row) => <Card key={c.code} className="stack"><div className="row between"><h2>{c.code}</h2><Pill tone={c.state === "On" ? "ok" : "warn"}>{({ On: "On", Off: "Off", Over: "Over", "Used up": "Used up", Later: "Starts later" } as Row)[c.state]}</Pill></div>
          <p><b>{c.text}</b></p><p className="muted small">{[c.min_order && `From ${pkr(c.min_order)}`, c.types.length > 0 && `Only ${c.types.map((t: string) => d.types[t].toLowerCase()).join(" and ")}`, c.start && `From ${day(c.start)}`, c.until && `Until ${day(c.until)}`, c.once ? "Once per customer" : "As often as they like", c.branch_ids.length ? "One branch" : "Every branch"].filter(Boolean).join(" · ")}</p>
          <p className="muted small">Used {c.max_uses ? `${c.used} of ${plural(c.max_uses, "time")}` : plural(c.used, "time")}{c.given > 0 && `, ${pkr(c.given)} given`}</p>
          <div className="buttons"><Button onClick={() => setEdit(c)}>Change</Button></div></Card>)}</div>
        {edit && <PromoForm key={edit.code ?? "new"} c={edit} d={d} onClose={() => setEdit(null)} />}
      </Page>)}</Loaded>
  );
}

function PromoForm({ c, d, onClose }: { c: Row; d: Row; onClose: () => void }) {
  const { act, busy } = useAct();
  const [f, set] = useForm<Row>({ code: c.code ?? "", kind: c.kind ?? "percent", value: c.value ?? "", most: c.most ?? "", min_order: c.min_order ?? "", start: c.start ?? "", until: c.until ?? "", max_uses: c.max_uses ?? "", once: c.once ?? true, types: c.types ?? [], on: c.on ?? true, everywhere: c.code ? !c.branch_ids.length : !!d.all_branches });
  return (
    <Dialog title={c.code ? `Change ${c.code}` : "New promo code"} onClose={onClose}>
      {!c.code && <Text label="Code" value={f.code} onChange={(v) => set("code")(v.toUpperCase().replace(/[^A-Z0-9]/g, ""))} maxLength={20} placeholder="EID10" hint="Letters and numbers, short and easy to type." />}
      <Tabs label="What does it give?" value={f.kind} onChange={set("kind")} options={[["percent", "Percent off"], ["amount", "PKR off"]]} />
      <Num label={f.kind === "percent" ? `Percent off (${d.most_percent} at most)` : "PKR off"} value={f.value} onChange={set("value")} />
      {f.kind === "percent" && <Num label="At most PKR off (optional)" value={f.most} onChange={set("most")} hint="Stops a very big order from getting a very big discount." />}
      <Num label={f.kind === "amount" ? "Smallest order in PKR" : "Smallest order in PKR (optional)"} value={f.min_order} onChange={set("min_order")} hint={f.kind === "amount" ? "At least twice the discount." : undefined} />
      <div className="row two"><Text label="First day (optional)" type="date" value={f.start} onChange={set("start")} /><Text label="Last day (optional)" type="date" value={f.until} onChange={set("until")} /></div>
      <Num label="How many times in total (optional)" value={f.max_uses} onChange={set("max_uses")} step={1} />
      <Check label="Each phone number only once" on={f.once} onChange={set("once")} />
      <Many label="Only for (none = all orders)" value={f.types} onChange={set("types")} options={Object.entries(d.types) as [string, string][]} />
      {d.all_branches && <Check label="Counts at every branch" on={f.everywhere} onChange={set("everywhere")} />}
      <Toggle label="Switched on" on={f.on} onChange={set("on")} />
      <Button kind="main" busy={!!busy} disabled={f.code.length < 3 || !n(f.value) || (f.kind === "amount" && !n(f.min_order))} onClick={async () => { if (await act("promo.save", { ...f, new: !c.code })) onClose(); }}>Save code</Button>
    </Dialog>
  );
}

// ---------------------------------------------------------------- tax invoices: practice only
export function Tax() {
  const screen = useScreen("tax"), may = useMay();
  return (
    <Loaded of={screen}>{(d) => (
      <Page sub="For the Sindh Revenue Board (SRB). Not live: no bill is sent as a real invoice.">
        <Note tone="warn"><b>Talk to the owner and the accountant first.</b> They decide which tax applies, the rates, and whether tax is inside your prices. After that the live version can be built.</Note>
        {may("tax.manage") && <TaxForm key={d.updated_at ?? "new"} d={d} />}
        {d.mode !== "off" && <><h2>Your last paid bills, as SRB would see them</h2>{!d.rows.length && <p className="muted">No paid bills yet.</p>}
          <div className="grid two">{d.rows.map((r: Row) => <TaxBill key={r.bill_no} r={r} d={d} />)}</div></>}
      </Page>)}</Loaded>
  );
}

function TaxForm({ d }: { d: Row }) {
  const { act, busy } = useAct(), [f, set] = useForm<Row>({ mode: d.mode, pos_id: d.pos_id ?? "", name: d.name ?? "", ntn: d.ntn ?? "", rate_cash: d.rate_cash ?? "", rate_card: d.rate_card ?? "" });
  return <Card className="stack">
    <Tabs label="Mode" value={f.mode} onChange={set("mode")} options={Object.entries(d.modes) as [string, string][]} />
    <p className="muted small">{({ off: "Nothing happens.", practice: "The app only shows the numbers. Nothing leaves the app.", test: "You can send single bills to SRB marked as Test. They do not count as real invoices." } as Row)[f.mode]}</p>
    {f.mode !== "off" && <><div className="row two"><Num label="Tax % when paid in cash" value={f.rate_cash} onChange={set("rate_cash")} /><Num label="Tax % for card, bank or wallet" value={f.rate_card} onChange={set("rate_card")} /></div><p className="muted small">Ask your accountant for both rates.</p></>}
    {f.mode === "test" && <><div className="row two"><Text label="POS ID from SRB" inputMode="numeric" value={f.pos_id} onChange={set("pos_id")} /><Text label="NTN" value={f.ntn} onChange={set("ntn")} /></div><Text label="Registered name" value={f.name} onChange={set("name")} />
      {!d.login_ready && <Note tone="warn">The SRB username and password are not on the server yet. They go into Render, Environment: SRB_POS_USER and SRB_POS_PASS. Never type them here or in a chat.</Note>}</>}
    <div className="buttons"><Button kind="main" busy={!!busy} disabled={f.mode !== "off" && (f.rate_cash === "" || f.rate_card === "")} onClick={() => act("tax.save", f)}>Save</Button></div></Card>;
}

function TaxBill({ r, d }: { r: Row; d: Row }) {
  const { act, busy } = useAct(), p = r.payload, [all, setAll] = useState(false);
  const line = (a: string, v: number, sign = "") => <div className="total"><span className="muted">{a}</span><span>{sign}{pkr(v)}</span></div>;
  return <Card className="stack"><div className="row between"><h3>{r.bill_no}</h3>{r.test && <Pill tone={r.test.ok ? "ok" : "bad"}>{r.test.ok ? "Test accepted" : "Test refused"}</Pill>}</div>
    <div>{line("Food", p.saleValue)}{p.serviceCharges > 0 && line("Service charge", p.serviceCharges)}{p.extraCharges > 0 && line("Other charges and delivery", p.extraCharges)}{line(`Tax ${num(p.rateValue)}%`, p.taxAmount)}{p.discountAmount > 0 && line("Discount", p.discountAmount, "− ")}
      <div className="total"><b>SRB total</b><b>{pkr(p.netAmount)}</b></div><div className="total"><b>The guest paid</b><b>{pkr(r.paid)}</b></div></div>
    {r.questions.length > 0 && <Note tone="warn"><b>Ask the accountant:</b><ul>{r.questions.map((q: string) => <li key={q}>{q}</li>)}</ul></Note>}
    {r.test && !r.test.ok && <p className="bad-text small">{r.test.message}</p>}
    <div className="buttons"><Button onClick={() => setAll(true)}>Show everything</Button>{d.mode === "test" && !r.test?.ok && <Button busy={busy === "tax.test"} disabled={!d.login_ready} onClick={() => act("tax.test", { bill_no: r.bill_no })}>Send as test</Button>}</div>
    {all && <Dialog title={r.bill_no} onClose={() => setAll(false)}><Area label="What SRB would get" readOnly rows={18} value={JSON.stringify(p, null, 2)} onChange={() => undefined} /></Dialog>}</Card>;
}
