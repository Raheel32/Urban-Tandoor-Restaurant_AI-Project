// Customers: live chats, complaints, chat history, accounts, loyalty, ratings and leads.
import { useEffect, useRef, useState } from "react";
import type { Row } from "../api";
import { download } from "../device";
import { clock, day, howLong, num, pkr, plural, today, when } from "../format";
import { Icon } from "../icons";
import { useAct, useMay, useScreen, useShared } from "../state";
import { STATUS_TONE, TYPE } from "./orders";
import { Approval, Area, Bars, Button, Card, Check, Dialog, Empty, Loaded, Note, Num, Page, Pill, Search, Select, Stat, Table, Tabs, Text, Toggle, useForm, useSlow } from "../ui";

const QUICK = ["Ji, main dekh raha/rahi hoon. Ek minute.", "Aap ka order 10 minute mein pohanch jaye ga.", "Maazrat ke saath, yeh dish abhi khatam hai.", "Shukriya! Aur kuch madad chahiye?"];
const WHO: Row = { customer: "Customer", staff: "Staff", assistant: "AI assistant", bot: "AI assistant" };

function Talk({ messages, follow }: { messages: Row[]; follow?: boolean }) {
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => { if (follow && box.current) box.current.scrollTop = box.current.scrollHeight; }, [follow, messages.length]);
  return <div className="talk" ref={box} tabIndex={0} aria-label="Messages">{messages.map((m, i) => <div key={i} className={m.from === "customer" ? "customer" : m.from === "staff" ? "staff" : "assistant"}>
    <small className="muted">{m.from === "staff" ? m.name || "Staff" : WHO[m.from] ?? "AI assistant"} {clock(m.at)}</small><div className="bubble">{m.text}</div></div>)}</div>;
}

export function LiveChats({ part }: { part: string }) {
  const { go } = useShared(), [sid, setSid] = useState(part), screen = useScreen("chats", { sid }, 4), { act, busy } = useAct(), [text, setText] = useState("");
  const rows = screen.data?.rows as Row[] | undefined;
  useEffect(() => { if (rows?.length && !rows.some((r) => r.sid === sid)) setSid(rows[0].sid); }, [rows, sid]);
  const send = async (words: string) => { if (words.trim() && await act("chat.reply", { sid, text: words })) setText(""); };
  return (
    <Loaded of={screen}>{(d) => {
      const c = d.chat?.sid === sid ? d.chat : null, waiting = d.rows.filter((r: Row) => r.state === "waiting" || !r.picked_by);
      return (
        <Page sub="Customers who asked for a real person. While you answer, the AI stays quiet." actions={waiting.length > 0 && <Pill tone="warn" icon="clock">{waiting.length} waiting</Pill>}>
          {!d.on && <Note tone="warn">Talking to staff is switched off in the settings (LIVE_CHAT_ENABLED).</Note>}
          {!d.rows.length ? <Empty title="Nobody is waiting" icon="chat">When a customer asks for staff, a sound plays and the chat appears here. If nobody answers within {d.wait_minutes} minutes, the assistant apologises and takes over again.</Empty>
            : <div className="split"><section className="stack">{d.rows.map((r: Row) => <button key={r.sid} type="button" aria-pressed={r.sid === sid} className={`card${r.sid === sid ? " picked" : ""}`} onClick={() => { setSid(r.sid); setText(""); }}>
              <span className="row between"><b>{r.name}</b>{r.picked_by ? <Pill tone="ok">{r.picked_by}</Pill> : <Pill tone="warn" icon="clock">{howLong(r.minutes)}</Pill>}</span>{r.reason && <small className="muted">{r.reason}</small>}</button>)}</section>
              {c ? <Card>
                <div className="row between"><div><h2>{c.name}</h2><p className="muted small">{[c.phone, c.branch, c.orders.join(", ")].filter(Boolean).join(" · ")}</p></div><Button icon="ai" busy={busy === "chat.back"} onClick={() => act("chat.back", { sid })}>Return to AI</Button></div>
                {c.reason && <Note tone="warn" icon="info">{c.reason}</Note>}
                {c.cart.length > 0 && <p className="small">In the cart: {c.cart.map((x: Row) => `${x.qty}x ${x.name}`).join(", ")}</p>}
                {c.before.length > 0 && <details><summary>Before they asked for staff</summary><Talk messages={c.before} /></details>}
                <Talk messages={c.messages} follow />
                <div className="buttons quick">{QUICK.map((q) => <Button key={q} onClick={() => setText(q)}>{q}</Button>)}</div>
                <form className="row end" onSubmit={(e) => { e.preventDefault(); void send(text); }}><div style={{ flex: "1 1 200px" }}><Text label="Reply to the customer (they see your first name)" value={text} onChange={setText} maxLength={1000} /></div><Button type="submit" kind="main" icon="send" busy={busy === "chat.reply"} disabled={!text.trim()}>Send</Button></form>
                {c.orders.length > 0 && <Button kind="quiet" onClick={() => go("today")}>Open today's orders</Button>}
              </Card> : <Card className="ghost">{null}</Card>}</div>}
        </Page>
      );
    }}</Loaded>
  );
}

export function ChatHistory() {
  const [search, setSearch] = useState(""), [staff, setStaff] = useState(false), [sid, setSid] = useState(""), screen = useScreen("chat-history", { search: useSlow(search), staff: staff ? 1 : "", sid });
  return (
    <Page sub="Read past chats to see where the assistant can do better. Phone numbers are hidden." actions={screen.data && <Pill icon="clock">Kept for {screen.data.keep_hours} hours</Pill>}>
      <div className="row"><Search value={search} onChange={setSearch} placeholder="Search words, e.g. late or refund" /><Check label="Only chats with staff" on={staff} onChange={setStaff} /></div>
      <Loaded of={screen}>{(d) => (!d.rows.length ? <Empty title="No chats found" icon="search" /> : <div className="split">
        <section className="stack">{d.rows.map((r: Row) => <button key={r.sid} type="button" className={`card${r.sid === sid ? " picked" : ""}`} aria-pressed={r.sid === sid} onClick={() => setSid(r.sid)}><span>{r.first || "Chat"}</span><span className="row between"><small className="muted">{when(String(r.updated_at))} · {plural(r.messages, "message")}</small><Pill tone={r.staff ? "ok" : "info"}>{r.staff ? "Staff joined" : "AI only"}</Pill></span></button>)}</section>
        {d.chat ? <Card>{d.chat.orders.length > 0 && <p>Orders from this chat: <b>{d.chat.orders.join(", ")}</b></p>}<Talk messages={d.chat.messages} /></Card> : <p className="card muted">Choose a chat to read it.</p>}</div>)}</Loaded>
    </Page>
  );
}

export function Complaints() {
  const [show, setShow] = useState<"open" | "resolved" | "all">("open"), screen = useScreen("complaints", { show }, 20), [no, setNo] = useState("");
  return (
    <Page sub="Look into it, keep internal notes, and answer clearly" actions={<Tabs label="Show" value={show} onChange={setShow} options={[["open", "Open"], ["resolved", "Resolved"], ["all", "All"]]} />}>
      <Loaded of={screen}>{(d) => {
        const c = d.rows.find((x: Row) => x.no === no) ?? d.rows[0];
        return (<>{!c ? <Empty title={show === "open" ? "No open complaints" : "No complaints here"} /> : <div className="split">
          <section className="stack">{d.rows.map((x: Row) => <button key={x.no} type="button" aria-pressed={x === c} className={`card${x === c ? " picked" : ""}`} onClick={() => setNo(x.no)}><span className="row between"><b>{x.kind}</b><Pill tone={x.status === "resolved" ? "ok" : "warn"}>{x.status_text}</Pill></span><small className="muted">{x.customer} · {howLong(x.age)} ago</small></button>)}</section>
          <OneComplaint key={c.no} c={c} max={d.max_credit} /></div>}
          {Object.keys(d.week).length > 0 && <Card><h3>Last 7 days</h3><Bars label="Complaints in the last 7 days" rows={Object.entries(d.week) as [string, number][]} /></Card>}</>);
      }}</Loaded>
    </Page>
  );
}
function OneComplaint({ c, max }: { c: Row; max: number }) {
  const { act, busy } = useAct(), [note, setNote] = useState(""), [f, set] = useForm<Row>({ message: "", credit: "", manager: "", manager_pin: "" });
  return (
    <Card>
      <div className="row between"><div><h2>{c.kind}</h2><p className="muted small">{c.no} · {when(c.created_at)} · from the {c.source}</p></div><Pill tone={c.status === "resolved" ? "ok" : "warn"}>{c.status_text}</Pill></div>
      <blockquote style={{ margin: 0 }}>“{c.text}”</blockquote>
      <div className="card soft"><b>{c.order_no}</b>{c.order && <p className="small">{c.order.items}<br /><span className="muted">{c.order.status_text} · {pkr(c.order.total)}{c.order.rider && ` · rider ${c.order.rider}`}</span></p>}</div>
      <div className="stack"><b><Icon name="lock" size={16} /> Internal notes <span className="muted small">(the customer never sees these)</span></b>
        {c.notes.map((n: Row, i: number) => <p key={i} className="small" style={{ display: "block" }}><b>{n.by}</b> {clock(n.at)}: {n.text}</p>)}
        {c.status !== "resolved" && <div className="row end"><div style={{ flex: "1 1 200px" }}><Text label="New note" value={note} onChange={setNote} maxLength={500} /></div><Button busy={busy === "complaint.note"} disabled={!note.trim()} onClick={async () => { if (await act("complaint.note", { complaint_no: c.no, text: note })) setNote(""); }}>Add note</Button></div>}</div>
      {c.status === "resolved" ? <Note tone="ok">Resolved by {c.resolution.by}: {c.resolution.message}{c.resolution.credit_pkr ? ` Credit ${pkr(c.resolution.credit_pkr)} until ${day(c.resolution.credit_until)}.` : ""}</Note>
        : <div className="card edge-bad"><Area label="Message the customer will see" value={f.message} onChange={set("message")} maxLength={400} placeholder="Maazrat! Rider ko samjha diya gaya hai." hint={`${f.message.length} of 400`} />
          <Num label="Money off their next order (PKR, empty = none)" max={max} value={f.credit} onChange={set("credit")} />
          {Number(f.credit) > 0 && <Approval permission="discounts.approve" f={f} set={set} />}
          <Button kind="main" icon="circle" busy={busy === "complaint.resolve"} disabled={!f.message.trim()} onClick={async () => { await act("complaint.resolve", { complaint_no: c.no, ...f, credit: Number(f.credit) || 0 }); set("manager_pin")(""); }}>Send and mark resolved</Button></div>}
    </Card>
  );
}

export function Suggestions() {
  const [show, setShow] = useState<"new" | "done" | "all">("new"), screen = useScreen("suggestions", { show }, 30), { act, busy } = useAct();
  return (
    <Page sub="What guests wrote in the suggestion box. They are anonymous unless they left a number for an answer." actions={<Tabs label="Show" value={show} onChange={setShow} options={[["new", "New"], ["done", "Done"], ["all", "All"]]} />}>
      <Loaded of={screen}>{(d) => (!d.rows.length ? <Empty title={show === "new" ? "No new suggestions" : "Nothing here yet"} icon="chat">Guests find the box on the page of the QR stand (Store settings, QR stand).</Empty>
        : <div className="grid two">{d.rows.map((s: Row) => <Card key={s.id}><p dir="auto" style={{ overflowWrap: "anywhere" }}>{s.text}</p>
          <small className="muted">{when(s.at)}{s.branch ? ` · written at ${s.branch}` : " · not at a counter"}{s.done_by && ` · done by ${s.done_by}`}</small>
          <div className="buttons">{s.phone && <a className="btn" href={`tel:${s.phone}`}>Call {s.phone}</a>}{s.status === "new" && <Button icon="check" busy={busy === s.id} onClick={() => act("suggestion.done", { id: s.id }, s.id)}>Done</Button>}</div></Card>)}</div>)}</Loaded>
    </Page>
  );
}

export function Customers() {
  const [search, setSearch] = useState(""), screen = useScreen("customers", { search: useSlow(search) }), [phone, setPhone] = useState("");
  return (
    <Page sub="Accounts made in the ordering app: what they spent, their points, addresses and last orders">
      <Search value={search} onChange={setSearch} placeholder="Search by name or number" />
      <Loaded of={screen}>{(d) => {
        const c = d.rows.find((r: Row) => r.phone === phone) ?? d.rows[0];
        return !c ? <Empty title={search ? "Nobody matches" : "No customer accounts yet"} icon="user" /> : <div className="split">
          <section className="stack">{d.rows.map((r: Row) => <button key={r.phone} type="button" aria-pressed={r === c} className={`card${r === c ? " picked" : ""}`} onClick={() => setPhone(r.phone)}><span className="row between"><b>{r.name}</b><Pill>{plural(r.orders, "order")}</Pill></span><small className="muted">{r.phone}</small></button>)}</section>
          <OneCustomer key={c.phone} c={c} /></div>;
      }}</Loaded>
    </Page>
  );
}
function OneCustomer({ c }: { c: Row }) {
  const { act, busy } = useAct(), may = useMay(), [called, setCalled] = useState(false), [sure, setSure] = useState(false), [pin, setPin] = useState<string | null>(null);
  const more = useScreen("customer", { phone: c.phone });
  const paused = c.locked_until && new Date(c.locked_until) > new Date();
  return (
    <div className="stack"><Card><div className="row between"><div><h2>{c.name}</h2><p className="muted"><a href={`tel:${c.phone}`}>{c.phone}</a></p></div><Pill icon="book">Since {day(c.created_at)}</Pill></div>
      <p className="muted small">{plural(c.orders, "order")} from the app · last login {c.last_login_at ? day(c.last_login_at) : "never"}</p>
      <Loaded of={more}>{(p) => <>
        <div className="grid three stats"><Stat label="Money spent" value={pkr(p.spent)} note={`${plural(p.completed, "completed order")}, all branches`} /><Stat label="Average order" value={pkr(Math.round(p.average))} /><Stat label="Points" value={num(p.points)} note={`Worth ${pkr(p.points)}`} /></div>
        <h3>Last orders</h3>{p.last.length ? <div className="list">{p.last.map((o: Row) => <div key={o.no} className="list-row"><span><b>{o.items}</b><br /><small className="muted">{o.no} · {when(o.at)} · {TYPE[o.type]?.[0]} · {o.branch}</small></span><span className="right">{pkr(o.total)}<br /><Pill tone={STATUS_TONE[o.status]}>{o.status_text}</Pill></span></div>)}</div> : <p className="muted">No orders yet.</p>}
        <h3>Saved addresses</h3>{p.addresses.length ? <div className="list">{p.addresses.map((a: Row, i: number) => <div key={i} className="list-row"><span>{a.label && <b>{a.label}: </b>}{a.address}<br /><small className="muted">{[a.area, a.landmark].filter(Boolean).join(" · ")}</small></span></div>)}</div> : <p className="muted">No saved addresses.</p>}</>}</Loaded>
      {paused && <Note tone="warn">Login is paused until {clock(c.locked_until)} after too many wrong PINs.</Note>}
      <hr /><h3>Forgotten PIN</h3><p className="muted small">Call the number on the account back, so you know it is really them. Then make a new PIN.</p>
      <Check label="I called this number and spoke to the customer" on={called} onChange={setCalled} />
      <Button kind="main" busy={busy === "customer.pin"} disabled={!called} onClick={async () => { const r = await act("customer.pin", { phone: c.phone, called }); if (r) { setPin(r.pin); setCalled(false); } }}>Make a new PIN</Button></Card>
      {may("customers.delete") && <Card tone="bad"><h3 className="bad-text">Delete account</h3><p className="muted small">Removes the login, the saved addresses and the points. Orders stay in the records. This cannot be undone.</p>
        <Check label="Yes, delete this account (the customer asked)" on={sure} onChange={setSure} /><Button kind="danger" icon="trash" busy={busy === "customer.delete"} disabled={!sure} onClick={() => act("customer.delete", { phone: c.phone, sure })}>Delete account</Button></Card>}
      {pin && <Dialog title="The new PIN" onClose={() => setPin(null)}><p>Read this to the customer now. It is shown only once; they can change it in the app.</p><p style={{ fontSize: 40, letterSpacing: 8, textAlign: "center" }}><b>{pin}</b></p><Button kind="main" onClick={() => setPin(null)}>Done</Button></Dialog>}</div>
  );
}

const PERIOD: [string, string][] = [["7", "7 days"], ["30", "30 days"], ["90", "90 days"]];
export function Loyalty() {
  const [days, setDays] = useState("30"), [phone, setPhone] = useState(""), [find, setFind] = useState(""), screen = useScreen("loyalty", { days, phone: find }), { act, busy } = useAct(), may = useMay();
  return (
    <Page sub="Points customers earn and use, in all branches together" actions={<Tabs label="Period" value={days} onChange={setDays} options={PERIOD} />}>
      {screen.error && screen.data && <Note tone="warn">{screen.error}</Note>}
      <Loaded of={screen.data ? { ...screen, error: null } : screen}>{(d) => (<>
        <div className="grid four stats"><Stat label="Members" value={num(d.members)} /><Stat label="Points not used yet" value={num(d.owed)} note={`Worth ${pkr(d.owed)}`} /><Stat label="Points given" value={num(d.given)} note={`${num(d.bonus)} as a bonus`} /><Stat label="Points used" value={num(d.used)} /></div>
        <Card><h2>How points work</h2><div className="pills"><Pill icon="cash">PKR {num(d.rules.pkr_per_point)} = 1 point</Pill><Pill icon="gift">1 point = PKR 1 off</Pill><Pill icon="circle">Use from {num(d.rules.min_points)} points</Pill><Pill icon="pot">Up to {num(d.rules.max_percent)}% of the food</Pill>{d.rules.bonus_every > 0 && <Pill icon="star">Every {d.rules.bonus_every}th order from {pkr(d.rules.bonus_min)}: {num(d.rules.bonus_points)} extra</Pill>}</div>
          <Toggle label="Customers earn and use points" hint="When off, nobody earns or uses points; the balances are kept." on={d.on} disabled={!may("store.manage") || !!busy} onChange={(on) => act("loyalty.on", { on })} /></Card>
        <Card><h2>Bring more guests</h2>
          <Toggle label="Refer a friend" hint={`A member's friend makes an account with their link. After the friend's first completed order both get one extra stamp. ${plural(d.extra.friends, "friend")} came in this period, ${num(d.extra.friends_waiting)} have not ordered yet.`} on={d.extra.referral_on} disabled={!d.on || !may("store.manage") || !!busy} onChange={(on) => act("loyalty.extra", { what: "referral", on })} />
          <Toggle label="Wheel after an order" hint={`One spin per completed order: ${d.extra.prizes.join(", ")} points, on average ${num(d.extra.spin_average)}. ${plural(d.extra.spins, "spin")} in this period.`} on={d.extra.spin_on} disabled={!d.on || !d.extra.prizes.length || !may("store.manage") || !!busy} onChange={(on) => act("loyalty.extra", { what: "spin", on })} />
          {!d.extra.spin_on && <Note tone="warn">Prize draws tied to a purchase may be restricted by law in Pakistan. Ask a lawyer before you switch the wheel on.</Note>}</Card>
        <form className="row end" onSubmit={(e) => { e.preventDefault(); setFind(phone.trim()); }}><Text label="One customer's points: mobile number" type="tel" value={phone} onChange={setPhone} placeholder="0300 1234567" /><Button type="submit" icon="search">Show</Button></form>
        {d.member && <><h2>{d.member.name || "Customer"}: {num(d.member.points)} points</h2><Table rows={d.member.history} empty="No points yet." columns={[{ key: "what", label: "What" }, { key: "at", label: "When", show: (h) => when(h.at) }, { key: "ref", label: "Order or bill" }, { key: "by", label: "By" }, { key: "points", label: "Points", right: true, show: (h) => num(h.points) }]} /></>}
        <h2>Members with the most points</h2><Table rows={d.rows} empty="Nobody has earned points yet." columns={[{ key: "name", label: "Member" }, { key: "phone", label: "Number" }, { key: "earned", label: "Earned", right: true, show: (m) => num(m.earned) }, { key: "used", label: "Used", right: true, show: (m) => num(m.used) }, { key: "points", label: "Not used yet", right: true, show: (m) => <b>{num(m.points)}</b> },
          { key: "can", label: "Status", show: (m) => (m.points >= d.rules.min_points ? <Pill tone="ok">Can use points</Pill> : <Pill tone="warn">Needs {num(d.rules.min_points - m.points)} more</Pill>) }]} /></>)}</Loaded>
    </Page>
  );
}

const Stars = ({ n }: { n: number | null }) => <span className="row" style={{ gap: 3 }}><b>{n ?? "–"}</b><Icon name="star" size={16} /></span>;
export function Ratings() {
  const { me } = useShared(), [days, setDays] = useState("30"), [all, setAll] = useState(false), [low, setLow] = useState(false), screen = useScreen("ratings", { days, all: all ? 1 : "" }), { act, busy } = useAct(), may = useMay();
  return (
    <Page sub="What customers think of the food and the service" actions={<Tabs label="Period" value={days} onChange={setDays} options={PERIOD} />}>
      {me.branches.length > 1 && <Check label="All my branches together" on={all} onChange={setAll} />}
      <Loaded of={screen}>{(d) => (<>
        <div className="grid four stats"><Stat label="Food" value={<Stars n={d.total.food} />} /><Stat label="Service" value={<Stars n={d.total.service} />} /><Stat label="Ratings" value={num(d.total.ratings)} /><Stat label="With 1 or 2 stars" tone={d.total.low ? "bad" : undefined} value={num(d.total.low)} /></div>
        {all && <Table rows={d.branches} columns={[{ key: "name", label: "Branch" }, { key: "food", label: "Food" }, { key: "service", label: "Service" }, { key: "ratings", label: "Ratings", right: true }, { key: "low", label: "1 or 2 stars", right: true }]} />}
        {!d.total.ratings ? <Empty title="No ratings in this period" icon="star">Customers are asked {d.ask_minutes} minutes after their order is completed, in the app and on WhatsApp.</Empty> : <>
          <div className="row between"><h2>Newest ratings</h2><Check label="Only 1 or 2 stars" on={low} onChange={setLow} /></div>
          <div className="grid two">{d.recent.filter((r: Row) => r.low || !low).map((r: Row) => <Card key={r.order_no} tone={r.low ? "bad" : undefined}><div className="row between"><b>{r.customer || "Customer"}</b><small className="muted">{when(r.at)}</small></div><div className="row"><span className="row">Food <Stars n={r.food} /></span>{r.service && <span className="row">Service <Stars n={r.service} /></span>}</div>{r.comment && <p>“{r.comment}”</p>}<small className="muted">{r.order_no} · {r.source === "whatsapp" ? "WhatsApp" : "App"}{r.complaint_no && ` · complaint ${r.complaint_no}`}</small></Card>)}</div>
          <h2>Dishes</h2><Table rows={d.dishes} empty="Nobody has rated a single dish yet." columns={[{ key: "name", label: "Dish" }, { key: "average", label: "Average", show: (x) => <Stars n={x.average} /> }, { key: "ratings", label: "Ratings", right: true }, { key: "low", label: "1 or 2 stars", right: true }]} /></>}
        <Card><Toggle label="Show dish stars to customers" hint={`On the website and in the app's menu, once a dish has ${d.public_min} ratings. Comments are never shown.`} on={d.public} disabled={!may("store.manage") || !!busy} onChange={(on) => act("ratings.public", { on })} /></Card></>)}</Loaded>
    </Page>
  );
}

export function Leads() {
  const [f, set] = useForm({ consent: "yes", source: "", branch: "", days: "", since: "" }), screen = useScreen("leads", f), { act, busy } = useAct(), may = useMay();
  const yes = screen.data?.rows.filter((r: Row) => r.ok).length ?? 0;
  const save = async () => { const r = await act("leads.export", f); if (r) download(`offers_list_${today()}.csv`, r.csv); };
  return (
    <Page sub="Customers who said yes to offers. Send offers only to them." actions={may("leads.export") && <Button kind="main" icon="file" busy={!!busy} disabled={!yes} onClick={save}>Download {yes} numbers</Button>}>
      <Loaded of={screen}>{(d) => (<>
        <div className="grid two stats"><Stat label="Said yes" value={num(d.yes)} /><Stat label="Switched off" value={num(d.no)} /></div>
        <Card><div className="row two"><Select label="Show" value={f.consent} onChange={set("consent")} options={[["yes", "Said yes"], ["no", "Said no"], ["all", "All"]]} /><Select label="Has ordered at" value={f.branch} onChange={set("branch")} options={[["", "Any branch"], ...Object.entries(d.branches) as [string, string][]]} />
          <Select label="Last order" value={f.days} onChange={set("days")} options={[["", "Any time"], ["30", "In the last 30 days"], ["90", "In the last 90 days"]]} /><Select label="Where they said it" value={f.source} onChange={set("source")} options={[["", "Anywhere"], ...Object.entries(d.sources) as [string, string][]]} /><Text label="Changed on or after" type="date" value={f.since} onChange={set("since")} /></div></Card>
        <Table rows={d.rows} empty="Nobody matches. Customers appear here once they tick “Send me offers”." columns={[{ key: "name", label: "Name" }, { key: "phone", label: "Number" }, { key: "ok", label: "Offers", show: (r) => <Pill tone={r.ok ? "ok" : "plain"}>{r.ok ? "Said yes" : "No"}</Pill> }, { key: "since", label: "Since", show: (r) => day(r.since) }, { key: "source", label: "How" }, { key: "orders", label: "Orders", right: true }, { key: "last_order", label: "Last order", show: (r) => (r.last_order ? day(r.last_order) : "–") }, { key: "branch", label: "Last branch" }]} />
        <p className="muted small">Numbers are hidden here. {may("leads.export") ? "Every download is written to the activity log. Keep the file private, and remove anyone who asks to stop." : "Only a manager can download the full numbers."}</p></>)}</Loaded>
    </Page>
  );
}
