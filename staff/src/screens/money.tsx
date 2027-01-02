// Money: bills (discount, points, payments, void) and the day (start, cash in and out, blind count, close).
import { lazy, Suspense, useEffect, useRef, useState } from "react";
import type { Row } from "../api";
import { download } from "../device";
import { clock, day, num, pkr, plural, when } from "../format";
import { useAct, useMay, useScreen, useShared } from "../state";
import { Approval, Button, Card, Dialog, Loaded, More, Note, Num, Page, Pill, Select, Stat, Table, Tabs, Text, useForm, useNarrow, useSlow } from "../ui";
import { PayGift } from "./giftcards";
import { TYPE } from "./orders";

const ScanCard = lazy(async () => ({ default: (await import("./scan")).ScanCard }));      // the QR reader is loaded when it is needed

const DISCOUNTS = ["Regular guest", "Complaint", "Staff meal", "Bank promotion", "Manager offer", "Other"];
/** The bill exactly, then the next round amounts a guest is likely to hand over: 3,240 -> 3,500, 4,000, 5,000 */
const roundUps = (n: number) => [...new Set([500, 1000, 5000].map((s) => Math.ceil(n / s) * s))].filter((x) => x > n);
const VOIDS = ["Wrong order billed", "Customer left without paying", "Duplicate bill", "Other"];

export function Bills({ part }: { part: string }) {
  const screen = useScreen("bills", {}, 12), { act, busy } = useAct(), { go } = useShared(), may = useMay();
  const [all, setAll] = useState(false), [allReady, setAllReady] = useState(false), side = useRef<HTMLDivElement>(null), narrow = useNarrow();
  const pick = part || screen.data?.open[0]?.bill_no, waiting = screen.data ? screen.data.ready.length + screen.data.open.length : 0;
  const make = async (r: Row) => { const b = await act("bill.create", { order_no: r.order_no, reservation_no: r.reservation_no, order_nos: r.order_nos }, r.key ?? r.order_no); if (b) go(`bills/${b.bill_no}`); };
  useEffect(() => { if (part && narrow && screen.data) side.current?.scrollIntoView({ block: "start" }); }, [part, narrow, !screen.data]);      // eslint-disable-line
  return (
    <Loaded of={screen}>{(d) => (
      <Page>
        {!d.day_open && <Note tone="warn">The day has not been started: bills can be made, but payments wait. {may("day.manage") ? <button type="button" className="link-btn" onClick={() => go("day")}>Start the day</button> : "Ask a manager to start the day."}</Note>}
        <div className="bills">
          <section className="stack">
            <Card><div className="row between"><h2>Not paid yet</h2><span className="muted">{waiting ? `${plural(waiting, "bill")}, ${pkr([...d.open.map((b: Row) => b.balance), ...d.ready.map((r: Row) => r.total)].reduce((s: number, n: number) => s + n, 0))}` : ""}</span></div>
              {waiting === 0 && <p className="muted">Everything is paid. New orders appear here until they are billed.</p>}
              <div className="list">
                {d.open.map((b: Row) => <div key={b.bill_no} className={`list-row${b.bill_no === pick ? " picked" : ""}`}><span className="grow"><b>{b.customer}</b><small className="muted">{b.bill_no}{b.status === "PARTIALLY_PAID" && ", part paid"}</small></span><b className="amount">{pkr(b.balance)}</b>
                  <Button aria-pressed={b.bill_no === pick} onClick={() => go(`bills/${b.bill_no}`)}>{b.bill_no === pick || !may("payments.take") ? "Open" : "Pay"}</Button></div>)}
                {d.ready.slice(0, allReady ? undefined : 8).map((r: Row) => <div key={r.key ?? r.order_no} className="list-row"><span className="grow"><b>{r.tables ? `Table ${r.tables.join(", ")}` : `${TYPE[r.type]?.[0]}, ${r.customer}`}</b><small className="muted">{r.tables ? `${r.customer}, ${plural(r.orders, "order")}` : `${r.order_no}, ${r.status_text.toLowerCase()}`}</small></span><b className="amount">{pkr(r.total)}</b>
                  <Button busy={busy === (r.key ?? r.order_no)} onClick={() => make(r)}>Make bill</Button></div>)}
              </div>
              {d.ready.length > 8 && <button type="button" className="link-btn" onClick={() => setAllReady(!allReady)}>{allReady ? "Show fewer" : `Show all ${d.ready.length} without a bill`}</button>}</Card>
            <Card><div className="row between"><h2>Paid today</h2><span className="muted">{d.done.length ? plural(d.done.length, "bill") : ""}</span></div>
              {!d.done.length && <p className="muted">No bill has been paid today.</p>}
              <div className="list">{d.done.slice(0, all ? undefined : 6).map((b: Row) => <button key={b.bill_no} type="button" className={`list-row${b.bill_no === pick ? " picked" : ""}`} onClick={() => go(`bills/${b.bill_no}`)}><span className="grow"><b>{b.customer}</b><small className="muted">{b.bill_no}{b.paid_with.length > 0 && `, ${b.paid_with.join(" + ").toLowerCase()}`}</small></span>{b.status !== "PAID" && <Pill tone="bad">Void</Pill>}<span className="amount">{pkr(b.total)}</span></button>)}</div>
              {d.done.length > 6 && <button type="button" className="link-btn" onClick={() => setAll(!all)}>{all ? "Show fewer" : `Show all ${d.done.length}`}</button>}</Card>
          </section>
          <div ref={side} className="bill-side">{pick ? <Bill key={pick} no={pick} /> : <Card className="empty"><h2>No bill is open</h2><p className="muted">Press Make bill next to an order.</p></Card>}</div>
        </div>
      </Page>)}</Loaded>
  );
}

function Bill({ no }: { no: string }) {
  const pays = useMay()("payments.take");
  const [parts, setParts] = useState(1), screen = useScreen("bill", { bill_no: no, parts }), { act, busy } = useAct();
  const [room, setRoom] = useState<Row | null>(null), [window_, setWindow] = useState<"discount" | "void" | "receipt" | "split" | "code" | "gift" | "charges" | "whatsapp" | "room" | "scan" | null>(null);
  return (
    <Loaded of={screen}>{(b) => {
      const line = (label: string, value: unknown, minus = false) => (value ? <div className="total"><span className="muted">{label}</span><span className={minus ? "bad-text" : ""}>{minus && "− "}{pkr(value)}</span></div> : null);
      const open = ["UNPAID", "PARTIALLY_PAID"].includes(b.status);
      return (
        <Card className="bill">
          <div className="row between"><div><h2>{b.customer}</h2><p className="muted small">{b.bill_no} · {when(b.created_at)}</p></div>
            <div className="row"><Pill tone={b.status === "PAID" ? "ok" : b.status === "VOID" ? "bad" : "warn"}>{({ PAID: "Paid", VOID: "Void", PARTIALLY_PAID: "Part paid" } as Row)[b.status] ?? "To pay"}</Pill>
              <Button icon="print" aria-label="Print the bill" busy={busy === "bill.print"} onClick={() => act("bill.print", { bill_no: no })} />
              <More label="More for this bill" items={[b.status !== "VOID" && ["Send on WhatsApp", () => setWindow("whatsapp")], ["Show the receipt", () => setWindow("receipt")], b.can_change && [b.discount ? "Change the discount" : "Give a discount", () => setWindow("discount")], b.can_change && !b.discount && b.channel !== "foodpanda" && ["Use a promo code", () => setWindow("code")], b.can_change && ["Add a charge", () => setWindow("charges")], pays && open && b.channel !== "foodpanda" && b.day_open && ["Pay with a gift card", () => setWindow("gift")], open && ["Split the bill", () => setWindow("split")], b.status !== "VOID" && ["Void this bill", () => setWindow("void")]]} /></div></div>
          <ul className="lines">{(b.lines ?? []).map((l: Row, i: number) => <li key={i} className="total"><span><b>{l.qty}x</b> {l.item_name}</span><span>{pkr(l.line_total_pkr)}</span></li>)}</ul><hr />
          {line("Subtotal", b.subtotal)}{line(`Discount${b.discount?.reason ? ` (${b.discount.reason})` : ""}`, b.discount?.amount, true)}{line("Loyalty points", b.points, true)}{line("Tax", b.tax)}{line("Delivery", b.delivery_fee)}{(b.charges ?? []).map((c: Row) => <div key={c.id} className="total"><span className="muted">{c.label}{c.kind === "percent" && ` ${c.value}%`}{b.can_change && <> <button type="button" className="link-btn" disabled={!!busy} aria-label={`Remove ${c.label}`} onClick={() => (c.id.startsWith("room-") ? (setRoom(c), setWindow("room")) : act("bill.charge", { bill_no: no, remove: c.id }))}>Remove</button></>}</span><span>{pkr(c.amount)}</span></div>)}{line("Tips", b.tips)}{b.paid > 0 && open && line("Already paid", b.paid, true)}
          {b.delivery_fee_note && <p className="muted small">{b.delivery_fee_note}</p>}
          <div className="total big"><b>{open ? "To pay" : "Total"}</b><strong>{pkr(open ? b.balance : b.total)}</strong></div>
          {b.credits.map((c: Row) => <Note key={c.id} tone="ok" icon="gift">This customer has a complaint credit of <b>{pkr(c.amount)}</b> ({c.complaint_no}, approved by {c.approved_by}, until {day(c.until)}).<br /><Button busy={!!busy} onClick={() => act("bill.credit", { bill_no: no, credit_id: c.id })}>Use it on this bill</Button></Note>)}
          {(b.can_change || (b.points_on && b.status !== "VOID" && !b.members.length)) && b.channel !== "foodpanda" && <div className="buttons">{b.points_on && b.status !== "VOID" && !b.members.length && <Button icon="qr" onClick={() => setWindow("scan")}>Scan stamp card</Button>}{b.can_change && <Button icon="add" onClick={() => setWindow("charges")}>Add a charge</Button>}</div>}
          {window_ === "scan" && <Suspense fallback={null}><ScanCard no={no} onClose={() => setWindow(null)} /></Suspense>}
          {b.points_on && b.status !== "VOID" && <Points b={b} />}
          {open && !pays && <Note>Print the bill for the guest. The cashier takes the payment.</Note>}
          {open && pays && (b.channel === "foodpanda" ? <Foodpanda b={b} /> : b.day_open ? <Pay key={`${b.balance}`} b={b} /> : <Note tone="warn">Start the day before taking payments.</Note>)}
          {window_ === "receipt" && <Dialog title="Receipt" onClose={() => setWindow(null)}><pre>{b.receipt}</pre><Button icon="file" onClick={() => download(`${no}.txt`, b.receipt, "text/plain")}>Download</Button></Dialog>}
          {window_ === "split" && <Dialog title="Split the bill" onClose={() => { setWindow(null); setParts(1); }}><Num label="Split equally between how many people?" min={1} max={30} step={1} value={parts} onChange={(v) => setParts(Math.max(1, Math.min(30, Math.floor(Number(v)) || 1)))} />
            {b.shares && <><div className="pills">{b.shares.map((s: number, i: number) => <Pill key={i}>{pkr(s)}</Pill>)}</div><p className="muted">Take one payment per person, with any payment method.</p></>}</Dialog>}
          {window_ === "charges" && <AddCharge b={b} onClose={() => setWindow(null)} />}
          {window_ === "whatsapp" && <SendBill no={no} onClose={() => setWindow(null)} />}
          {window_ === "room" && room && <NoRoom no={no} c={room} onClose={() => setWindow(null)} />}
          {b.status === "PAID" && <Button wide icon="chat" onClick={() => setWindow("whatsapp")}>Send the bill on WhatsApp</Button>}
          {window_ === "discount" && <Discount b={b} onClose={() => setWindow(null)} />}
          {window_ === "gift" && <PayGift b={b} onClose={() => setWindow(null)} />}
          {window_ === "code" && <PromoCode no={no} onClose={() => setWindow(null)} />}
          {window_ === "void" && <Void b={b} onClose={() => setWindow(null)} />}
        </Card>
      );
    }}</Loaded>
  );
}

function Pay({ b }: { b: Row }) {
  const { act, busy } = useAct(), { me } = useShared();
  const [f, set] = useForm({ method: b.method as string, amount: String(b.balance), tip: "0", other: "", received: String(b.balance), reference: "" });
  const amount = Number(f.amount) || 0, tip = f.tip === "other" ? Number(f.other) || 0 : Math.round(amount * Number(f.tip)) / 100, all = Math.round((amount + tip) * 100) / 100;
  useEffect(() => { set("received")(String(all)); }, [all]);                                       // eslint-disable-line
  const change = (Number(f.received) || 0) - all, cash = f.method === "cash", extra = tip > 0 || amount !== b.balance, stop = !!busy || !amount || (cash && change < 0);
  const take = (print: boolean) => act("bill.pay", { bill_no: b.bill_no, method: f.method, amount, tip, received: Number(f.received), reference: f.reference, print }, print ? "print" : "pay");
  return (
    <div className="pay">
      <h3 id="how">How is the guest paying?</h3>
      <div className="choices" role="group" aria-labelledby="how">{([["cash", "Cash", "cash"], ["card", "Card", "card"], ["online", "Online", "qr"]] as const).map(([v, t, i]) => <Button key={v} icon={i} aria-pressed={f.method === v} onClick={() => set("method")(v)}>{t}</Button>)}</div>
      <details open={extra || undefined}><summary>Add a tip, or pay only a part</summary><div className="stack">
        <div className="row two"><Num label="Amount (PKR)" max={b.balance} value={f.amount} onChange={set("amount")} />
          <Select label="Tip" value={f.tip} onChange={set("tip")} options={[["0", "No tip"], ...me.tips.map((t) => [String(t), `${t}%`] as [string, string]), ["other", "Other amount"]]} /></div>
        {f.tip === "other" && <Num label="Tip (PKR)" value={f.other} onChange={set("other")} />}</div></details>
      {cash ? <><Num label="Cash from the guest (PKR)" value={f.received} onChange={set("received")} />
        {all > 0 && <div className="buttons quick" role="group" aria-label="Cash the guest gave">{[all, ...roundUps(all)].map((n) => <Button key={n} aria-pressed={Number(f.received) === n} onClick={() => set("received")(String(n))}>{n === all ? "Exact" : num(n)}</Button>)}</div>}
        <div className={`total change ${change < 0 ? "bad" : "ok"}`} role="status"><b>{change < 0 ? "Missing" : "Give back"}</b><b>{pkr(Math.abs(change))}</b></div></>
        : <>{f.method === "online" && <Raast amount={all} />}<Text label={f.method === "online" ? "Transfer number (optional)" : "Card slip number (optional)"} value={f.reference} onChange={set("reference")} /></>}
      <Button kind="main" className="big" wide icon="print" busy={busy === "print"} disabled={stop} onClick={() => take(true)}>{f.method === "online" ? `${pkr(all)} arrived, print bill` : `Take ${pkr(all)} and print`}</Button>
      {!b.auto_print && <Button wide busy={busy === "pay"} disabled={stop} onClick={() => take(false)}>{f.method === "online" ? "It arrived, do not print" : "Take payment without printing"}</Button>}
    </div>
  );
}

/** Normally settled by itself when Foodpanda's rider takes the food; this is for when the day was closed then. */
function Foodpanda({ b }: { b: Row }) {
  const { act, busy } = useAct();
  return <><Note>Foodpanda pays this order later. It does not go in the cash drawer.</Note><Button kind="main" className="big" wide busy={!!busy} disabled={!b.day_open} onClick={() => act("bill.pay", { bill_no: b.bill_no, method: "foodpanda" })}>{b.day_open ? "Settle as Foodpanda" : "Start the day first"}</Button></>;
}

/** Opens WhatsApp with the bill written in it. The link is an ordinary one, so no pop-up blocker stops it. */
function SendBill({ no, onClose }: { no: string; onClose: () => void }) {
  const { act } = useAct(), [typed, setTyped] = useState<string | null>(null), screen = useScreen("bill-share", { bill_no: no, phone: useSlow(typed ?? "", 400) });
  return (
    <Dialog title="Send the bill on WhatsApp" onClose={onClose}>
      <Loaded of={screen}>{(d) => { const phone = typed ?? d.known; return <>
        <Text label="Guest's mobile number" type="tel" value={phone} onChange={setTyped} placeholder="0300 1234567" hint={phone && !d.ok ? "This is not a Pakistani mobile number yet." : d.known && typed === null ? "The number from the order. Ask the guest if it is right." : undefined} />
        <pre>{d.text}</pre>
        <p className="muted small">WhatsApp opens with this message. Press Send there. It goes from the WhatsApp number of this phone or computer.</p>
        {d.link && phone ? <a className="btn main big wide" href={d.link} target="_blank" rel="noreferrer" onClick={() => { void act("bill.whatsapp", { bill_no: no, phone }); }}>Open WhatsApp</a> : <Button kind="main" className="big" wide disabled>Open WhatsApp</Button>}
      </>; }}</Loaded>
    </Dialog>
  );
}

function NoRoom({ no, c, onClose }: { no: string; c: Row; onClose: () => void }) {
  const { act, busy } = useAct(), [f, set] = useForm<Row>({ manager: "", manager_pin: "" });
  return (
    <Dialog title={`Remove ${c.label}?`} onClose={onClose}>
      <p>This is the price of the room ({pkr(c.amount)}). Taking it off is like giving a discount, so it needs approval.</p>
      <Approval permission="discounts.approve" f={f} set={set} />
      <div className="buttons"><Button onClick={onClose}>Keep it</Button><Button kind="danger" busy={!!busy} onClick={async () => { if (await act("bill.charge", { bill_no: no, remove: c.id, ...f })) onClose(); set("manager_pin")(""); }}>Remove it</Button></div>
    </Dialog>
  );
}

/** The cashier decides what fits this guest: one from the list, or a one-time charge. */
function AddCharge({ b, onClose }: { b: Row; onClose: () => void }) {
  const { act, busy } = useAct(), { go } = useShared(), may = useMay(), [f, set] = useForm({ label: "", value: "" }), on = (b.charges ?? []).map((c: Row) => c.id);
  const add = async (body: Row, id: string) => { if (await act("bill.charge", { bill_no: b.bill_no, ...body }, id)) onClose(); };
  return (
    <Dialog title="Add a charge" onClose={onClose}>
      <p className="muted">The guest sees the name and the amount on the bill. Tell them before you add it.</p>
      {b.ready_charges.length > 0 ? <div className="list">{b.ready_charges.map((c: Row) => <div key={c.id} className="list-row"><span className="grow"><b>{c.label}</b><small className="muted">{c.kind === "percent" ? `${c.value}% of the food` : pkr(c.value)}</small></span><Button busy={busy === c.id} disabled={!!busy || on.includes(c.id)} aria-label={`Add ${c.label}`} onClick={() => add({ id: c.id }, c.id)}>{on.includes(c.id) ? "Added" : "Add"}</Button></div>)}</div>
        : <p className="muted small">There are no ready charges yet.{may("charges.manage") ? <> <button type="button" className="link-btn" onClick={() => go("charges")}>Make a list</button></> : " A manager can make a list in Store settings."}</p>}
      <hr /><h3>One-time charge</h3>
      <div className="row two"><Text label="Name on the bill" value={f.label} onChange={set("label")} placeholder="Cake cutting" maxLength={30} /><Num label="Amount (PKR)" min={1} value={f.value} onChange={set("value")} /></div>
      <Button kind="main" busy={busy === "one"} disabled={!!busy || f.label.trim().length < 2 || !Number(f.value)} onClick={() => add({ label: f.label, value: Number(f.value) }, "one")}>Add this charge</Button>
    </Dialog>
  );
}

/** The code the guest scans. Nobody tells us when the money comes, so a person must look in the bank app. */
function Raast({ amount }: { amount: number }) {
  const { data } = useScreen("raast", { amount: useSlow(amount) });
  if (!data?.code) return null;
  return (
    <div className="pay-code"><img src={data.code.image} alt={`Raast QR code to pay ${pkr(data.code.amount)}`} /><b>Scan to pay {pkr(data.code.amount)}</b><span className="muted small">{data.code.title}, {data.code.account}</span>
      <Note tone="warn">Check your bank app before you press the button. A screenshot from the guest is not proof.</Note></div>
  );
}

function Points({ b }: { b: Row }) {
  const { act, busy } = useAct(), [phone, setPhone] = useState(""), [use, setUse] = useState<string | null>(null), no = b.bill_no;
  return (
    <details><summary>Loyalty points{b.points ? ` (${num(b.points)} used)` : b.members[0] ? ` (${num(b.members[0].points)} available)` : ""}</summary><div className="stack">
      {!b.members.length && <><p className="muted small">Does the guest have an app account, or do they order on WhatsApp? Add their number: this bill then earns points.</p>
        <div className="row end"><Text label="Customer's mobile number" type="tel" value={phone} onChange={setPhone} placeholder="0300 1234567" /><Button busy={!!busy} disabled={!phone} onClick={() => act("bill.points", { bill_no: no, what: "add", phone })}>Add customer</Button></div></>}
      {b.members.map((m: Row) => <div key={m.phone} className="stack"><p><b>{m.name || "Customer"}</b> · {m.masked} · {num(m.points)} points</p>
        {b.can_change && !b.points_staff && (m.locked ? <p className="muted small">These points were earned on WhatsApp before the app account was made. The customer must send us a WhatsApp message from this number first.</p>
          : m.usable > 0 ? <><div className="row end"><Num label="Points to use (1 point = PKR 1)" step={1} min={1} max={m.usable} value={use ?? m.usable} onChange={setUse} /><Button busy={!!busy} onClick={() => act("bill.points", { bill_no: no, what: "use", phone: m.phone, points: Number(use ?? m.usable) })}>Use points</Button></div><p className="muted small">Only for the customer who is here: ask to see the points on their phone.</p></>
            : <p className="muted small">Not enough points to use on this bill yet.</p>)}</div>)}
      {b.points_staff && b.can_change && <Button busy={!!busy} onClick={() => act("bill.points", { bill_no: no, what: "remove" })}>Take the {num(b.points_staff.points)} points off again</Button>}
    </div></details>
  );
}
function PromoCode({ no, onClose }: { no: string; onClose: () => void }) {
  const { act, busy } = useAct(), [f, set] = useForm<Row>({ code: "", phone: "" });
  return (
    <Dialog title="Use a promo code" onClose={onClose}>
      <Text label="Code" value={f.code} onChange={(v) => set("code")(v.toUpperCase())} maxLength={30} autoCapitalize="characters" autoComplete="off" />
      <Text label="Guest's mobile number (optional)" type="tel" value={f.phone} onChange={set("phone")} placeholder="0300 1234567" hint="Needed when the code counts once per customer and the order has no number." />
      <Button kind="main" busy={!!busy} disabled={f.code.trim().length < 3} onClick={async () => { if (await act("bill.code", { bill_no: no, ...f })) onClose(); }}>Use this code</Button>
    </Dialog>
  );
}
function Discount({ b, onClose }: { b: Row; onClose: () => void }) {
  const { act, busy } = useAct(), [f, set] = useForm<Row>({ kind: "percent", value: "", reason: DISCOUNTS[0], detail: "", manager: "", manager_pin: "" });
  return (
    <Dialog title="Discount" onClose={onClose}>
      <Tabs label="Kind of discount" value={f.kind} onChange={set("kind")} options={[["percent", "Percent"], ["amount", "Amount in PKR"]]} />
      <Num label={f.kind === "percent" ? "Percent off" : "PKR off"} value={f.value} onChange={set("value")} />
      <Select label="Reason" value={f.reason} onChange={set("reason")} options={DISCOUNTS} /><Text label="Details (optional)" value={f.detail} onChange={set("detail")} />
      <Approval permission="discounts.approve" f={f} set={set} />
      <div className="buttons">{b.discount && <Button busy={!!busy} onClick={async () => { if (await act("bill.discount", { bill_no: b.bill_no, remove: true })) onClose(); }}>Remove the discount</Button>}
        <Button kind="main" busy={!!busy} disabled={!Number(f.value)} onClick={async () => { if (await act("bill.discount", { bill_no: b.bill_no, ...f, value: Number(f.value) })) onClose(); set("manager_pin")(""); }}>Apply discount</Button></div>
    </Dialog>
  );
}
function Void({ b, onClose }: { b: Row; onClose: () => void }) {
  const { act, busy } = useAct(), [f, set] = useForm<Row>({ reason: VOIDS[0], detail: "", manager: "", manager_pin: "" });
  return (
    <Dialog title={`Void ${b.bill_no}`} onClose={onClose}>
      {b.payments?.length > 0 && <Note tone="warn">Money already taken is refunded and recorded in today's day close.</Note>}
      <Select label="Reason" value={f.reason} onChange={set("reason")} options={VOIDS} /><Text label="Details (optional)" value={f.detail} onChange={set("detail")} />
      <Approval permission="voids.approve" f={f} set={set} />
      <div className="buttons"><Button onClick={onClose}>Keep the bill</Button><Button kind="danger" busy={!!busy} onClick={async () => { if (await act("bill.void", { bill_no: b.bill_no, ...f })) onClose(); set("manager_pin")(""); }}>Void this bill</Button></div>
    </Dialog>
  );
}

// ---------------------------------------------------------------- Day close
export function DayClose() {
  const [counted, setCounted] = useState<number | null>(null), screen = useScreen("day", { counted }, 30), { act, busy } = useAct();
  const [count, setCount] = useState(""), [notes, setNotes] = useState<Row | null>(null), [cash, setCash] = useState<string | null>(null), [move, setMove] = useState(false);
  const step = (n: number, text: string, on: boolean) => <button key={n} type="button" aria-pressed={on} disabled>{n} {text}</button>;
  return (
    <Loaded of={screen}>{(d) => (
      <Page sub={d.day ? `${d.day.day_no} · opened ${when(d.day.opened_at)} by ${d.day.opened_by} · opening cash ${pkr(d.day.opening_float)}` : "The day has not been started"} actions={d.day && <Button icon="cash" onClick={() => setMove(true)}>Cash in or out</Button>}>
        {!d.day && <Card className="narrow"><h2>Start the day</h2><p className="muted">Count the cash in the drawer. Accepting orders and taking payments need an open day.</p>
          <Num label="Opening cash in the drawer (PKR)" value={cash ?? d.default_float} onChange={setCash} /><Button kind="main" icon="play" busy={!!busy} onClick={() => act("day.start", { opening_float: Number(cash ?? d.default_float) })}>Start day</Button></Card>}
        {d.day && <>
          <div className="grid four stats"><Stat label="Cash sales" icon={d.count ? undefined : "lock"} value={d.count ? pkr(d.count.cash) : "Hidden"} note={d.count ? undefined : "Shown after you count"} /><Stat label="Card" value={pkr(d.totals.card)} /><Stat label="Online" value={pkr(d.totals.online)} />{d.totals.foodpanda > 0 && <Stat label="Foodpanda" value={pkr(d.totals.foodpanda)} note="They pay you later" />}{d.totals.gift > 0 && <Stat label="Gift cards used" value={pkr(d.totals.gift)} note="Paid when the card was sold" />}<Stat label="Tips" value={pkr(d.totals.tips)} />
            <Stat label="Bills paid" value={d.totals.bills_paid} /><Stat label="Discounts" value={pkr(d.totals.discounts)} note={d.totals.points ? `and ${num(d.totals.points)} points` : undefined} /><Stat label="Voids" value={d.totals.voids} /><Stat label="Refunds" value={pkr(d.totals.refunds)} /></div>
          {d.partly_paid.length > 0 && <Note tone="bad">Partly paid bills. Finish or void them before closing: {d.partly_paid.join(", ")}</Note>}
          {d.unpaid.length > 0 && <Note tone="warn">Unpaid bills: {d.unpaid.join(", ")}</Note>}
          {d.with_riders.length > 0 && <Note tone="warn" icon="bike">Cash still with riders, not in the drawer: {d.with_riders.map((r: Row) => `${r.name} ${pkr(r.cash)}`).join(", ")}. Receive it under Riders before you count.</Note>}
          <Card><div className="tabs" aria-label="Steps">{step(1, "Count cash", !d.count)}{step(2, "Check and close", !!d.count)}</div>
            {!d.count ? <div className="narrow stack"><p className="muted">Count all the cash in the drawer, the opening cash too. What the system expects is shown only after your count.</p>
              <Tabs label="How to count" value={notes ? "notes" : "total"} onChange={(v) => { setNotes(v === "notes" ? {} : null); setCount(""); }} options={[["total", "Type the total"], ["notes", "Count by notes"]]} />
              {notes ? <Notes list={d.notes} value={notes} onChange={(n, total) => { setNotes(n); setCount(String(total)); }} /> : <Num label="Cash counted (PKR)" value={count} onChange={setCount} />}
              <Button kind="main" disabled={count === ""} onClick={() => setCounted(Number(count))}>Submit count</Button></div>
              : <CloseForm key={d.count.counted} c={d.count} d={d} notes={notes} back={() => { setCounted(null); setNotes(null); setCount(""); }} />}</Card>
          {d.moves.length > 0 && <><h2>Cash in and out today</h2><Table rows={d.moves} columns={[{ key: "reason", label: "Reason" }, { key: "at", label: "Time", show: (m) => clock(m.at) }, { key: "kind", label: "Kind", show: (m) => (m.kind === "IN" ? "Put in" : "Taken out") }, { key: "by", label: "By" }, { key: "approved_by", label: "Approved by" }, { key: "amount", label: "Amount", right: true, show: (m) => pkr(m.amount) }]} /></>}
        </>}
        {d.history.length > 0 && <><h2>Past days</h2><Table rows={d.history} columns={[{ key: "date", label: "Date", show: (h) => day(h.date) }, { key: "by", label: "Closed by" }, { key: "net_sales", label: "Net sales", right: true, show: (h) => pkr(h.net_sales) }, { key: "expected", label: "Expected", right: true, show: (h) => pkr(h.expected) }, { key: "counted", label: "Counted", right: true, show: (h) => <>{pkr(h.counted)}{h.notes && <small className="muted"><br />{Object.entries(h.notes as Row).sort((a, b) => Number(b[0]) - Number(a[0])).map(([v, n]) => (v === "1" ? `coins ${num(n)}` : `${num(v)} × ${n}`)).join(", ")}</small>}</> },
          { key: "over_short", label: "Difference", show: (h) => <><Pill tone={h.over_short === 0 ? "ok" : "bad"}>{h.over_short === 0 ? "Matches" : `${h.over_short < 0 ? "Short" : "Over"} ${pkr(Math.abs(h.over_short))}`}</Pill>{h.note && <small className="muted"><br />{h.note}</small>}</> }, { key: "to_bank", label: "To bank", right: true, show: (h) => pkr(h.to_bank) }]} /></>}
        {move && <CashMove onClose={() => setMove(false)} />}
      </Page>)}</Loaded>
  );
}
/** How many of each note; the total adds itself up. Coins are typed as one amount. */
function Notes({ list, value, onChange }: { list: number[]; value: Row; onChange: (notes: Row, total: number) => void }) {
  const shown = list.filter((n) => n >= 10 && n !== 75), add = (v: Row) => Object.entries(v).reduce((s, [k, n]) => s + Number(k) * (Number(n) || 0), 0);
  const set = (k: number, v: string) => { const next = { ...value, [k]: Math.max(0, Math.floor(Number(v)) || 0) || "" }; onChange(next, add(next)); };
  return (
    <div className="notes">{shown.map((n) => <label key={n}><b>{num(n)}</b><span className="muted">×</span><input type="number" inputMode="numeric" min={0} step={1} aria-label={`How many ${num(n)} rupee notes`} value={value[n] ?? ""} onChange={(e) => set(n, e.target.value)} onWheel={(e) => e.currentTarget.blur()} /><span className="right">{num(n * (Number(value[n]) || 0))}</span></label>)}
      <label><b>Coins</b><span /><input type="number" inputMode="numeric" min={0} step={1} aria-label="All coins together, in rupees" value={value[1] ?? ""} onChange={(e) => set(1, e.target.value)} onWheel={(e) => e.currentTarget.blur()} /><span className="right">{num(value[1] || 0)}</span></label>
      <div className="total big"><b>Counted</b><strong>{pkr(add(value))}</strong></div></div>
  );
}
/** The same sum the server made, in words: how much should be there, and what to look at when it is not. */
function WhyThis({ c, d }: { c: Row; d: Row }) {
  const p = c.parts, line = (label: string, n: number, sign = "+") => (n || sign === "" ? <div className="total"><span>{label}</span><span>{sign && `${sign} `}{pkr(n)}</span></div> : null), short = c.difference < 0;
  const look = [d.with_riders.length > 0 && `Riders still have cash: ${d.with_riders.map((r: Row) => `${r.name} ${pkr(r.cash)}`).join(", ")}. It is not counted as cash sales yet, so if they already gave it to you, receive it under Riders.`,
    short ? "Was cash taken out for shopping, ice or a supplier, and not written down? Record it with Cash in or out." : "Was change or other cash put in the drawer, and not written down? Record it with Cash in or out.",
    short ? "Was a card or online payment pressed as Cash?" : "Was a cash payment pressed as Card or Online, or was a bill paid but never marked as paid?",
    short ? "Did a guest get too much change?" : "Did a guest get too little change?", "Count the notes once more, also the ones under the tray."].filter(Boolean) as string[];
  return (
    <>
      <Note tone={c.difference ? "bad" : "ok"}><b>{!c.difference ? "The drawer is right." : short ? `${pkr(-c.difference)} is missing from the drawer.` : `There is ${pkr(c.difference)} more in the drawer than there should be.`}</b><br />You counted {pkr(c.counted)}. The app says there should be {pkr(c.expected)}.</Note>
      <details open={c.difference !== 0 || undefined}><summary>How the app knows what should be there</summary>
        {line("Cash when the day started", p.opening, "")}{line("Bills paid in cash", p.sales)}{line("Tips in cash", p.tips)}{line("Cash put in", p.cash_in)}{line("Cash taken out", p.cash_out, "−")}{line("Cash given back to guests", p.refunds, "−")}
        <hr /><div className="total"><b>Should be in the drawer</b><b>{pkr(c.expected)}</b></div>
        <p className="muted small">Card, online and Foodpanda money is not in the drawer, so it is not in this sum.</p></details>
      {c.difference !== 0 && <Card className="soft"><h3>Check these first</h3><ul className="tips">{look.map((t) => <li key={t}>{t}</li>)}</ul><p className="muted small">Found it? Press Count again. If you can't find it, write a note and close the day: the note stays with this day.</p></Card>}
    </>
  );
}
function CloseForm({ c, d, notes, back }: { c: Row; d: Row; notes: Row | null; back: () => void }) {
  const { act, busy } = useAct(), [f, set] = useForm({ float_left: String(c.float_left), note: "" });
  return (
    <div className="stack">
      <div className="grid four stats"><Stat label="Counted" value={pkr(c.counted)} /><Stat label="Expected" value={pkr(c.expected)} /><Stat label="Difference" tone={c.difference ? "bad" : "ok"} value={pkr(c.difference)} /><Stat label="Net sales" value={pkr(c.net_sales)} /></div>
      <WhyThis c={c} d={d} />
      <div className="narrow stack"><Num label="Cash to leave in the drawer for the next day (PKR)" max={c.counted} value={f.float_left} onChange={set("float_left")} />
        <Text label={c.note_needed ? "Note (required: the drawer does not match)" : "Note (optional)"} value={f.note} onChange={set("note")} />
        <Button kind="main" icon="lock" busy={!!busy} disabled={c.note_needed && !f.note.trim()} onClick={async () => { if (await act("day.close", { counted: c.counted, float_left: Number(f.float_left), note: f.note, notes: notes ? Object.fromEntries(Object.entries(notes).filter(([, n]) => Number(n))) : undefined })) back(); }}>Close day</Button><Button icon="back" disabled={!!busy} onClick={back}>Count again</Button></div>
    </div>
  );
}
function CashMove({ onClose }: { onClose: () => void }) {
  const { act, busy } = useAct(), [f, set] = useForm<Row>({ kind: "IN", amount: "", reason: "", manager: "", manager_pin: "" });
  return (
    <Dialog title="Cash in or out" onClose={onClose}><Tabs label="Direction" value={f.kind} onChange={set("kind")} options={[["IN", "Put in"], ["OUT", "Take out"]]} />
      <Num label="Amount (PKR)" value={f.amount} onChange={set("amount")} /><Text label="Reason" value={f.reason} onChange={set("reason")} placeholder="e.g. paid the ice supplier" />
      {f.kind === "OUT" && <Approval permission="cash_out.approve" f={f} set={set} />}
      <Button kind="main" busy={!!busy} disabled={!Number(f.amount) || !f.reason.trim()} onClick={async () => { if (await act("day.move", { ...f, amount: Number(f.amount) })) onClose(); set("manager_pin")(""); }}>Record</Button></Dialog>
  );
}
