// Orders: the order board (new, cooking, ready, out for delivery), the kitchen display (tablet), riders, and today's log.
import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import type { Row } from "../api";
import { useSound } from "../app";
import { remember, ring } from "../device";
import { clock, howLong, num, pkr, plural, short, when } from "../format";
import { Icon, type IconName } from "../icons";
import { useAct, useMay, useScreen, useShared } from "../state";
import { Approval, Button, Card, Check, Dialog, Empty, Loaded, Many, More, Note, Num, Page, Pill, Search, Select, Stat, Table, Tabs, Text, Toggle, useForm, type Tone } from "../ui";

const LIVE = 8;       // seconds between two looks
export const TYPE: Record<string, [string, IconName]> = { pickup: ["Pickup", "bag"], dine_in: ["Dine-in", "chair"], delivery: ["Delivery", "bike"], foodpanda: ["Foodpanda", "bag"] };
/** Foodpanda orders are pickup orders for the kitchen; people look for them under their own name. */
export const typeOf = (o: Row): string => o.partner?.id ?? o.type;
const SOURCE: Record<string, string> = { chat: "Chat", app: "App", whatsapp: "WhatsApp", api: "Staff", staff: "Staff", website: "Website" };
const GUEST = ["Guest had an emergency", "Guest changed their mind", "Wrong order entered"];       // for cancelling; rejecting has only the others
const REASONS = ["Item not available", "Kitchen too busy", "Could not reach the customer", "Outside delivery area", "Duplicate order", "Other"];
export const STATUS_TONE: Record<string, Tone> = { PENDING: "warn", CONFIRMED: "info", READY: "ok", OUT_FOR_DELIVERY: "warn", COMPLETED: "ok", REJECTED: "bad", CANCELLED: "bad" };

export const Lines = ({ lines }: { lines: Row[] }) => (
  <ul className="lines">{lines.map((l, i) => <li key={i}><b>{l.qty}x</b> {l.name}{l.extras.length > 0 && ` + ${l.extras.join(", ")}`}
    {l.parts.map((p: Row, j: number) => <small key={j} className="muted">{p.qty}x {p.name}</small>)}{l.note && <small><Icon name="info" size={14} /> {l.note}</small>}</li>)}</ul>
);

/** How the kitchen is doing with this order: the minutes left, or how late it is. */
export function pace(o: Row): { tone: Tone; text: string; icon: IconName } {
  const left = (o.estimate || 20) - (o.cooking ?? 0);
  if (left < 0) return { tone: "bad", text: `${howLong(-left)} late`, icon: "warn" };
  if (left <= (o.estimate || 20) / 4) return { tone: "warn", text: `${left} min left`, icon: "clock" };
  return { tone: "ok", text: `${left} min left`, icon: "clock" };
}

function Reason({ order, status, title, onClose }: { order: Row; status: string; title: string; onClose: () => void }) {
  const cancel = status === "CANCELLED", reasons = cancel ? [...GUEST, ...REASONS] : REASONS, ready = ["READY", "OUT_FOR_DELIVERY"].includes(order.status);
  const { act, busy } = useAct(), { go } = useShared(), may = useMay(), [f, set] = useForm({ reason: reasons[0], detail: "" }), [cooked, setCooked] = useState("");
  if (order.bill_no) return (                                        // the money comes first: a bill must never stay open for food that was cancelled
    <Dialog title={`${title} ${short(order.no)}`} onClose={onClose}>
      <Note tone="warn" icon="cash">This order is on bill {order.bill_no}{order.paid ? ", which is already paid" : ""}. Void the bill first (a manager approves it{order.paid ? " and the money goes back to the guest" : ""}). Then cancel the order here.</Note>
      <div className="buttons"><Button onClick={onClose}>Close</Button>{may("bills.manage") && <Button kind="main" onClick={() => go(`bills/${order.bill_no}`)}>Open the bill</Button>}</div>
    </Dialog>);
  return (
    <Dialog title={`${title} ${short(order.no)}`} onClose={onClose}>
      <p className="muted">{order.customer} · {pkr(order.total)}.{order.phone && " The customer is told."}</p>
      <Select label="Reason" value={f.reason} onChange={set("reason")} options={reasons} />
      <Text label="Details (optional)" value={f.detail} onChange={set("detail")} />
      {cancel && order.status === "CONFIRMED" && <Select label="Had the kitchen started cooking?" value={cooked} onChange={setCooked} options={[["", "Choose"], ["no", "No, the ingredients go back to stock"], ["yes", "Yes, count it as wastage"]]} />}
      {cancel && ready && <Note tone="warn">The food is already cooked: its ingredients are counted as wastage.</Note>}
      <div className="buttons"><Button onClick={onClose}>Keep the order</Button>
        <Button kind="danger" busy={!!busy} disabled={cancel && order.status === "CONFIRMED" && !cooked} onClick={async () => { if (await act("order.status", { order_no: order.no, status, ...f, cooked: ready || cooked === "yes" })) onClose(); }}>{title}</Button></div>
    </Dialog>
  );
}

/** Everything about one order (the board shows only what is needed for the next step). */
export function OrderCard({ o, top }: { o: Row; top: ReactNode }) {
  const may = useMay(), { act, busy } = useAct();
  const [type, icon] = TYPE[typeOf(o)] ?? [o.type, "bag"];
  const place = o.type === "dine_in" ? `Table ${o.table_no}` : o.type === "pickup" ? (o.pickup_at ? `Ready by ${clock(o.pickup_at)}` : "At the counter") : o.area;
  return (
    <Card className="order">
      <div className="row between"><h3 title={o.no}>{short(o.no)}</h3>{top}</div>
      <div className="pills"><Pill icon={icon}>{type}</Pill>{place && <Pill icon="pin">{place}</Pill>}<Pill>{SOURCE[o.source] ?? o.source}</Pill></div>
      <div><b>{o.customer}</b>{o.phone && <> · <a href={`tel:${o.phone}`}>{o.phone}</a></>}
        {o.address && <p className="muted small">{o.address}{o.landmark && ` · landmark: ${o.landmark}`}{o.ride_minutes && ` · about ${o.ride_minutes} min ride`}</p>}</div>
      {o.instructions && <Note icon="bike">For the rider: {o.instructions}</Note>}
      <Lines lines={o.lines} />
      {o.note && <Note tone="warn" icon="info">{o.note}</Note>}
      {o.needs_transfer && <Note tone="warn" icon="card">Online transfer: check that {pkr(o.total)} arrived before the food leaves.
        {may("bills.manage", "orders.handover") && <><br /><Button busy={!!busy} onClick={() => act("order.transfer", { order_no: o.no })}>Transfer received</Button></>}</Note>}
      <div className="end">
        {(o.transfer_by || o.called_by) && <p className="muted small">{o.transfer_by && `Transfer checked by ${o.transfer_by}. `}{o.called_by && `Customer called by ${o.called_by}.`}</p>}
        <div className="total"><span className="muted small">{o.payment}{o.fee ? ` · incl. ${pkr(o.fee)} delivery` : o.fee === 0 && o.type === "delivery" ? " · free delivery" : ""}{o.points ? ` · ${num(o.points)} points used` : ""}</span><strong>{pkr(o.total)}</strong></div>
        {o.rider && <p className="muted small">Rider: {o.rider.name}</p>}
      </div>
    </Card>
  );
}

// ---------------------------------------------------------------- printing for the kitchen screens
/** The address can switch it on: #/kitchen-display?autoprint=1&station=BBQ  (docs/PRINTER_SETUP.md) */
/** `follow` = use the branch's own setting. The order board does that only for the kitchen's accounts: a manager who looks at
 *  the board on another computer must not take the tickets away from the kitchen's printer. */
function useKitchenPrint(d: Row | null, follow = true) {
  const { act } = useAct(), { branch } = useShared();
  const fromAddress = useMemo(() => new URLSearchParams(window.location.hash.split("?")[1] ?? ""), []);
  const [on, setOn] = useState<boolean | null>(() => { const v = fromAddress.get("autoprint") ?? remember(`autoprint-${branch.id}`); return v === null ? null : ["1", "true", "yes"].includes(v); });
  const [station, setStation] = useState(() => fromAddress.get("station") ?? remember(`station-${branch.id}`) ?? "");
  const active = on ?? (follow && !!d?.auto_print), waiting = active && !!d?.cooking.some((o: Row) => !o.printed || (d.stations.length > 1 && station));
  const last = useRef("");
  useEffect(() => {
    const key = (d?.cooking ?? []).map((o: Row) => o.no).join() + station;
    if (!waiting || last.current === key) return;
    last.current = key;
    void act("order.autoprint", { station: station || undefined });
  }, [act, d, station, waiting]);
  return {
    print: (o: Row) => act("order.print", { order_no: o.no, station: station || undefined }),
    on: active, setOn: (v: boolean) => { setOn(v); remember(`autoprint-${branch.id}`, v ? "1" : "0"); },
    station, setStation: (v: string) => { setStation(v); remember(`station-${branch.id}`, v); }, stations: (d?.stations ?? []) as string[],
  };
}
type Printer = ReturnType<typeof useKitchenPrint>;
const PrintSettings = ({ p, onClose, d }: { p: Printer; onClose: () => void; d: Row }) => (
  <Dialog title="Printing on this screen" onClose={onClose}>
    <Toggle label="Print new tickets by itself" hint={`Every accepted order once, on ${d.paper_mm} mm paper, on the printer of this computer or tablet.`} on={p.on} onChange={p.setOn} />
    {p.stations.length > 1 && <Select label="This screen prints" value={p.station} onChange={p.setStation} options={[["", "All stations"], ...p.stations.map((s) => [s, s] as [string, string])]} />}
  </Dialog>
);

// ---------------------------------------------------------------- The order board
/** One order on the board: what it is, for whom, the dishes, and the one button for the next step. Its number opens the rest. */
function Ticket({ o, tone, time, address, money, children }: { o: Row; tone?: Tone; time: ReactNode; address?: boolean; money?: boolean; children: ReactNode }) {
  const may = useMay(), { act, busy } = useAct(), [open, setOpen] = useState(false);
  const what = o.type === "dine_in" ? `Table ${o.table_no}` : o.partner ? "Foodpanda" : o.walk_in ? "Takeaway" : o.type === "pickup" ? `Pickup${o.pickup_at ? ` at ${clock(o.pickup_at)}` : ""}` : `Delivery${o.area ? ` to ${o.area}` : ""}`;
  return (
    <article className={`card ticket${tone ? ` edge-${tone}` : ""}`} aria-label={`Order ${short(o.no)}`}>
      <div className="row between"><h3><button type="button" title={`${o.no}: show everything`} onClick={() => setOpen(true)}>{short(o.no)}<Icon name="info" size={16} /></button></h3>{time}</div>
      <p><b>{what}</b>{o.customer !== what && <><br /><span className="muted">{o.customer}</span></>}{(address || o.call_reasons) && o.phone && <> · <a href={`tel:${o.phone}`}>{o.phone}</a></>}</p>
      {address && o.address && <p className="small">{o.address}{o.landmark && ` (landmark: ${o.landmark})`}{o.instructions && <><br /><b>For the rider:</b> {o.instructions}</>}</p>}
      <Lines lines={o.lines} />
      {o.note && <Note tone="warn" icon="info">{o.note}</Note>}
      {o.needs_transfer && <Note tone="warn" icon="card">Online transfer: check that {pkr(o.total)} arrived before the food leaves.
        {may("bills.manage", "orders.handover") && <><br /><Button busy={!!busy} onClick={() => act("order.transfer", { order_no: o.no })}>Transfer received</Button></>}</Note>}
      <div className="end">{money && <div className="total"><small className="muted">{o.payment}</small><strong>{pkr(o.total)}</strong></div>}{children}</div>
      {open && <Dialog title={o.no} onClose={() => setOpen(false)}><OrderCard o={o} top={<Pill tone={STATUS_TONE[o.status]}>{o.status_text}</Pill>} /></Dialog>}
    </article>
  );
}

function NewTicket({ o, ready }: { o: Row; ready: boolean }) {
  const { act, busy } = useAct(), [called, setCalled] = useState(false), [reject, setReject] = useState(false);
  return (
    <Ticket o={o} tone="warn" money time={<span className="time warn">{o.age ? `${howLong(o.age)} ago` : "Just now"}</span>}>
      {o.call_reasons && <Note tone="warn" icon="phone"><b>Call to confirm first:</b> {o.call_reasons.join(", ")}.<Check label="I called and they confirmed" on={called} onChange={setCalled} /></Note>}
      <div className="buttons"><Button onClick={() => setReject(true)}>Reject</Button>
        <Button kind="main" busy={!!busy} disabled={!ready || (!!o.call_reasons && !called)} onClick={() => act("order.status", { order_no: o.no, status: "CONFIRMED", called })}>Accept</Button></div>
      {reject && <Reason order={o} status="REJECTED" title="Reject order" onClose={() => setReject(false)} />}
    </Ticket>
  );
}

function CookTicket({ o, p }: { o: Row; p: Printer }) {
  const { act, busy } = useAct(), may = useMay(), [cancel, setCancel] = useState(false), s = pace(o), cook = may("kitchen.update");
  return (
    <Ticket o={o} tone={s.tone === "bad" ? "bad" : undefined} time={<span className={`time ${s.tone === "ok" ? "" : s.tone}`} title={`Cooking for ${o.cooking ?? 0} of ${o.estimate || 20} min`}>{s.text}</span>}>
      <div className="buttons">
        {cook && <Button className="next" busy={!!busy} onClick={() => act("order.status", { order_no: o.no, status: "READY" })}>Mark ready</Button>}
        <More label={`More for ${short(o.no)}`} items={[cook && [o.printed ? "Print the ticket again" : "Print the ticket", () => void p.print(o)], o.can_cancel && ["Cancel this order", () => setCancel(true)]]} />
      </div>
      {cancel && <Reason order={o} status="CANCELLED" title="Cancel order" onClose={() => setCancel(false)} />}
    </Ticket>
  );
}

function ReadyTicket({ o, riders, p }: { o: Row; riders: Row[]; p: Printer }) {
  const { act, busy } = useAct(), may = useMay(), away = o.type === "delivery", gone = o.status === "OUT_FOR_DELIVERY", hand = may("orders.handover"), [cancel, setCancel] = useState(false);
  const move = (status: string) => act("order.status", { order_no: o.no, status });
  const rest: [string, () => void][] = [...(may("kitchen.update") && !gone ? [["Back to cooking", () => void move("CONFIRMED")], ["Print the ticket again", () => void p.print(o)]] as [string, () => void][] : []), ...(o.can_cancel ? [["Cancel this order", () => setCancel(true)]] as [string, () => void][] : [])];
  return (
    <Ticket o={o} address={away && hand} money={hand} tone={gone && o.on_road > (o.ride_minutes || 40) ? "bad" : undefined} time={<span className={`time ${gone ? "" : "ok"}`}>{gone ? `${howLong(o.on_road)} on the road` : "Ready"}</span>}>
      {hand && away && (riders.length > 0 || o.rider) && <Select label="Rider" value={o.rider?.phone ?? ""} disabled={!!busy} onChange={(v) => act("order.rider", { order_no: o.no, phone: v })}
        options={[["", "Not chosen yet"], ...riders.map((r) => [r.phone, r.name] as [string, string]), ...(o.rider && !riders.some((r) => r.phone === o.rider.phone) ? [[o.rider.phone, o.rider.name] as [string, string]] : [])]} />}
      <div className="buttons">
        {hand && <Button kind={gone ? "plain" : "main"} busy={!!busy} disabled={!gone && o.needs_transfer} onClick={() => move(away && !gone ? "OUT_FOR_DELIVERY" : "COMPLETED")}>{gone ? "Delivered" : away ? "Give to rider" : o.type === "dine_in" ? "Mark served" : "Handed over"}</Button>}
        {hand ? <More label={`More for ${short(o.no)}`} items={rest} /> : <Button icon="back" busy={!!busy} onClick={() => move("CONFIRMED")}>Back to cooking</Button>}
      </div>
      {cancel && <Reason order={o} status="CANCELLED" title="Cancel order" onClose={() => setCancel(false)} />}
    </Ticket>
  );
}

type Stage = "new" | "cooking" | "ready" | "out";
export function Board() {
  const screen = useScreen("board", {}, LIVE), may = useMay(), { go } = useShared(), p = useKitchenPrint(may("kitchen.update") ? screen.data : null, !may("orders.accept"));
  const [stage, setStage] = useState<Stage | null>(null), [settings, setSettings] = useState(false);
  return (
    <Loaded of={screen}>{(d) => {
      const cooking = [...(d.cooking ?? [])].sort((a: Row, b: Row) => (a.estimate - a.cooking) - (b.estimate - b.cooking));
      const columns = ([["new", "New", "warn", d.new, "No new orders. Orders from the chat, the app and WhatsApp appear here by themselves."],
        ["cooking", "Cooking", "plain", d.cooking && cooking, "Nothing is cooking. Accepted orders appear here."],
        ["ready", "Ready", "ok", d.ready, "Nothing is waiting to be handed over."],
        ["out", "Out for delivery", "plain", d.out, "No rider is on the road."]] as [Stage, string, Tone, Row[] | undefined, string][]).filter((x) => x[3]);
      const shown = stage ?? columns.find((x) => x[3]!.length)?.[0] ?? columns[0][0];                  // small screens show one stage at a time
      const column = ([key, title, tone, list, empty]: (typeof columns)[number]) => (
        <section key={key} className={`stage ${key}${key === shown ? " shown" : ""}`} aria-label={title}>
          <h2>{title}<b className={`badge ${tone}`}>{list!.length}</b></h2>
          {key === "cooking" && d.to_make.length > 0 && <details className="to-make"><summary>Still to make: {plural(d.to_make.reduce((s: number, x: Row) => s + x.qty, 0), "dish", "dishes")}</summary><div className="pills">{d.to_make.map((x: Row) => <Pill key={x.name}><b>{x.qty}x</b> {x.name}</Pill>)}</div></details>}
          {list!.length ? <div className="tickets">{list!.map((o) => key === "new" ? <NewTicket key={o.no} o={o} ready={d.day_ready} /> : key === "cooking" ? <CookTicket key={o.no} o={o} p={p} /> : <ReadyTicket key={o.no} o={o} riders={d.riders} p={p} />)}</div>
            : <p className="card muted">{empty}</p>}
        </section>);
      const after = columns.filter((x) => x[0] === "ready" || x[0] === "out");
      return (
        <Page actions={<>{may("orders.create") && <Button kind="main" icon="add" onClick={() => go("new-order")}>New order</Button>}{may("kitchen.update") && <><Button icon="print" onClick={() => setSettings(true)}>{p.on ? "Auto-print is on" : "Printing"}</Button><Button icon="pot" onClick={() => go("kitchen-display")}>Open kitchen screen</Button></>}</>}>
          {!d.day_ready && <Note tone="warn">The day has not been started. Orders wait here and can be accepted after that. {may("day.manage") ? <button type="button" className="link-btn" onClick={() => go("day")}>Start the day</button> : "Ask the cashier or a manager."}</Note>}
          {columns.length > 1 && <div className="stage-tabs"><Tabs label="Which orders" value={shown} onChange={setStage} options={columns.map(([key, title, , list]) => [key, key === "out" ? "On the road" : title, list!.length])} /></div>}
          <div className="board">{columns.filter((x) => x[0] === "new" || x[0] === "cooking").map(column)}{after.length > 0 && <div className="stage-pair">{after.map(column)}</div>}</div>
          {settings && <PrintSettings p={p} d={d} onClose={() => setSettings(false)} />}
        </Page>
      );
    }}</Loaded>
  );
}

// ---------------------------------------------------------------- Kitchen display (the tablet on the wall)
export function KitchenDisplay() {
  const screen = useScreen("kitchen", {}, LIVE), p = useKitchenPrint(screen.data), { act, busy } = useAct(), { branch, go } = useShared(), sound = useSound();
  const [settings, setSettings] = useState(false), [tapped, setTapped] = useState(false);
  useEffect(() => {                                        // keep the tablet's screen on, where the browser can
    let lock: { release: () => Promise<void> } | null = null, gone = false;
    const ask = async () => { try { const l = await (navigator as any).wakeLock?.request("screen"); gone ? l?.release() : (lock = l); } catch { /* not supported */ } };
    const back = () => { if (!document.hidden) void ask(); };
    void ask(); document.addEventListener("visibilitychange", back);
    return () => { gone = true; void lock?.release(); document.removeEventListener("visibilitychange", back); };
  }, []);
  const d = screen.data;
  const sorted = [...(d?.cooking ?? [])].sort((a: Row, b: Row) => (a.estimate - a.cooking) - (b.estimate - b.cooking));
  const late = sorted.filter((o) => pace(o).tone === "bad").length;
  return (
    <div className="kds">
      <header>
        <div className="grow"><h1>Kitchen display</h1><p className="muted">{branch.name} · sorted by lateness</p></div>
        {!sound.on ? <Button icon="mute" onClick={() => sound.set(true)}>Sound is off</Button> : !tapped && <Button icon="sound" onClick={() => { setTapped(true); ring("order"); }}>Tap to turn on sound</Button>}
        <Pill icon="pot">{sorted.length} cooking</Pill>{late > 0 && <Pill tone="bad" icon="warn">{late} late</Pill>}
        <Button icon="print" aria-label="Printing on this screen" onClick={() => setSettings(true)} /><Button icon="close" aria-label="Close the kitchen display" onClick={() => go("board")} />
      </header>
      {screen.error && <Note tone="bad">{screen.error}</Note>}
      {d && !sorted.length && <Empty title="Nothing to cook right now">New orders appear here by themselves.</Empty>}
      <div className="grid three cards even">{sorted.map((o: Row) => {
        const s = pace(o);
        return (
          <section key={o.no} className={`tile ${s.tone}`} aria-label={`Order ${short(o.no)}`}>
            <div className="row between"><h2>{short(o.no)}</h2><span className="muted">{o.type === "dine_in" ? `Table ${o.table_no}` : o.type === "delivery" ? o.area ?? "Delivery" : `Pickup${o.pickup_at ? ` ${clock(o.pickup_at)}` : ""}`}</span></div>
            <div className="row between"><Pill tone={s.tone} icon={s.icon}>{s.text}</Pill><span className="muted">{o.cooking ?? 0} of {o.estimate || 20} min</span></div>
            <Lines lines={o.lines} />
            {o.note && <Note tone="warn">{o.note}</Note>}
            <div className="buttons"><Button kind="main" icon="check" busy={busy === o.no} onClick={() => act("order.status", { order_no: o.no, status: "READY" }, o.no)}>Ready</Button></div>
          </section>);
      })}</div>
      {!!d?.ready.length && <><h2>Ready ({d.ready.length})</h2><div className="buttons" style={{ justifyContent: "flex-start" }}>{d.ready.slice(-8).map((o: Row) =>
        <Button key={o.no} icon="back" className="undo" onClick={() => act("order.status", { order_no: o.no, status: "CONFIRMED" }, o.no)}>Undo {short(o.no)} · {o.customer.split(" ")[0]}</Button>)}</div></>}
      {settings && d && <PrintSettings p={p} d={d} onClose={() => setSettings(false)} />}
    </div>
  );
}

// ---------------------------------------------------------------- Riders
export function Riders() {
  const screen = useScreen("riders", {}, 15), may = useMay(), { me, say } = useShared();
  const [edit, setEdit] = useState<Row | null>(null);
  return (
    <Loaded of={screen}>{(d) => (
      <Page sub="Riders on the road, the cash they hold, and their accounts" actions={may("riders.manage") && <Button kind="main" icon="add" onClick={() => setEdit({})}>Add rider</Button>}>
        <div className="grid three stats"><Stat label="On the road" value={d.on_road.reduce((s: number, r: Row) => s + r.orders, 0)} note={d.on_road.map((r: Row) => `${r.name} (${r.orders})`).join(", ")} />
          <Stat label="Cash with riders" value={pkr(d.cash_total)} /><Stat label="Payments to confirm" value={d.cards_total} /></div>
        {may("bills.manage") && <><h2>Cash to hand in</h2>
          {!d.day_open && d.held.length > 0 && <Note tone="warn">Start the day first: the cash goes into the drawer of an open day.</Note>}
          {d.held.length ? <div className="grid two">{d.held.map((r: Row) => <HandIn key={r.phone} r={r} open={d.day_open} />)}</div> : <p className="card muted">No rider is holding any money.</p>}</>}
        {may("riders.manage") && <><h2>Rider accounts</h2>
          <Table rows={d.riders} empty="No riders yet." columns={[{ key: "name", label: "Name" }, { key: "phone_text", label: "Phone" },
            { key: "branches", label: "Branches", show: (r) => me.branches.filter((b) => r.branch_ids.includes(b.id)).map((b) => b.name).join(", ") },
            { key: "active", label: "Status", show: (r) => <Pill tone={r.active ? "ok" : "plain"}>{r.active ? "Active" : "Off"}</Pill> },
            { key: "edit", label: "", right: true, show: (r) => <Button icon="edit" onClick={() => setEdit(r)}>Edit</Button> }]} />
          {d.link && <Card><div className="row between"><div><b>Rider login link</b><p className="muted small">{d.link}</p></div><Button onClick={() => navigator.clipboard?.writeText(d.link).then(() => say("Link copied.", "ok"))}>Copy</Button></div></Card>}</>}
        {d.past.length > 0 && <details><summary>Past hand-ins</summary><Table rows={d.past} columns={[{ key: "name", label: "Rider" }, { key: "at", label: "When", show: (h) => when(h.at) }, { key: "n", label: "Orders", right: true, show: (h) => h.order_nos.length },
          { key: "expected", label: "Expected", right: true, show: (h) => pkr(h.expected) }, { key: "counted", label: "Counted", right: true, show: (h) => pkr(h.counted) }, { key: "difference", label: "Difference", right: true, show: (h) => pkr(h.difference) }, { key: "note", label: "Note" }, { key: "by", label: "Received by" }]} /></details>}
        {edit && <RiderForm r={edit} onClose={() => setEdit(null)} />}
      </Page>)}</Loaded>
  );
}
function HandIn({ r, open }: { r: Row; open: boolean }) {
  const { act, busy } = useAct();
  const [off, setOff] = useState<string[]>([]), [f, set] = useForm<Row>({ counted: "", note: "", manager: "", manager_pin: "" });
  const [slips, setSlips] = useState<Row>({});
  const chosen = r.orders.filter((o: Row) => !off.includes(o.order_no)), owed = chosen.reduce((s: number, o: Row) => s + o.amount, 0);
  const diff = f.counted === "" ? 0 : Number(f.counted) - owed;
  const save = async () => { if (await act("rider.hand_in", { ...f, counted: Number(f.counted), phone: r.phone, order_nos: chosen.map((o: Row) => o.order_no) })) { set("counted")(""); set("note")(""); } set("manager_pin")(""); };
  return (
    <Card>
      <div className="row between"><div><h3>{r.name}</h3><p className="muted small">{r.phone_text}</p></div><strong>{pkr(r.cash)}</strong></div>
      {r.orders.length > 0 && <>
        {r.orders.map((o: Row) => <Check key={o.order_no} label={<>{o.order_no} · {pkr(o.amount)}</>} on={!off.includes(o.order_no)} onChange={(on) => setOff(on ? off.filter((x) => x !== o.order_no) : [...off, o.order_no])} />)}
        <div className="total"><span>Should be</span><strong>{pkr(owed)}</strong></div>
        <Num label="Cash you counted (PKR)" value={f.counted} onChange={set("counted")} />
        {diff !== 0 && <Note tone="warn">{pkr(Math.abs(diff))} {diff < 0 ? "missing" : "extra"}.</Note>}
        {diff !== 0 && <Text label={diff < 0 ? "Note (required)" : "Note"} value={f.note} onChange={set("note")} placeholder="e.g. gave wrong change to the customer" />}
        {diff < 0 && <Approval permission="cash_out.approve" f={f} set={set} />}
        <Button kind="main" icon="cash" busy={!!busy} disabled={!open || f.counted === "" || !chosen.length} onClick={save}>Receive cash</Button></>}
      {r.cards.map((o: Row) => <div key={o.order_no} className="row end"><Text label={`${o.online ? "Raast payment" : "Card slip"} for ${o.order_no}, ${pkr(o.amount)}`} hint={o.online ? "Look in the bank app first: is the money there?" : undefined} placeholder={o.online ? "Transfer number (optional)" : "Slip number (optional)"} value={slips[o.order_no] ?? ""} onChange={(v) => setSlips({ ...slips, [o.order_no]: v })} />
        <Button busy={!!busy} onClick={() => act("rider.card", { order_no: o.order_no, reference: slips[o.order_no] })}>{o.online ? "Money arrived" : "Confirm slip"}</Button></div>)}
    </Card>
  );
}
function RiderForm({ r, onClose }: { r: Row; onClose: () => void }) {
  const { act, busy } = useAct(), { me, branch } = useShared(), old = !!r.phone;
  const [f, set] = useForm({ name: r.name ?? "", phone: r.phone ?? "", pin: "", branch_ids: (r.branch_ids ?? [branch.id]) as string[], active: r.active ?? true });
  const mine = f.branch_ids.filter((b) => me.branches.some((x) => x.id === b));
  const save = async () => { if (await (old ? act("rider.save", { ...f, branch_ids: mine }) : act("rider.add", { ...f, branch_ids: mine }))) onClose(); };
  return (
    <Dialog title={old ? `Change ${r.name}` : "Add a rider"} onClose={onClose}>
      <Text label="Name" value={f.name} onChange={set("name")} maxLength={40} />
      {!old && <Text label="Phone number" type="tel" value={f.phone} onChange={set("phone")} placeholder="0300 1234567" hint="Riders log in with this number or their name." />}
      <Text label={old ? "New PIN (empty = keep the old one)" : "PIN (4 to 6 digits)"} type="password" inputMode="numeric" autoComplete="new-password" maxLength={6} value={f.pin} onChange={set("pin")} />
      <Many label="Branches" value={f.branch_ids} onChange={set("branch_ids")} options={me.branches.map((b) => [b.id, b.name])} />
      {old && <Toggle label="Can log in and get orders" on={f.active} onChange={set("active")} />}
      <Button kind="main" busy={!!busy} onClick={save}>{old ? "Save" : "Add rider"}</Button>
    </Dialog>
  );
}

// ---------------------------------------------------------------- Today log
export function Today() {
  const screen = useScreen("today", {}, 20), [search, setSearch] = useState(""), [status, setStatus] = useState(""), [type, setType] = useState(""), [open, setOpen] = useState<string | null>(null);
  return (
    <Loaded of={screen}>{(d) => {
      const words = search.trim().toLowerCase(), one = d.rows.find((o: Row) => o.no === open);
      const rows = d.rows.filter((o: Row) => (!status || o.status === status) && (!type || typeOf(o) === type) && (!words || `${o.no} ${o.customer}`.toLowerCase().includes(words)));
      return (
        <Page sub="Every order of today. Tap one for its dishes.">
          <div className="grid four stats"><Stat label="Orders" value={d.orders} /><Stat label="Completed" value={d.completed} /><Stat label="Rejected or cancelled" value={d.stopped} />{d.sales !== null && <Stat label="Completed sales" value={pkr(d.sales)} />}</div>
          <Note>These are order totals. Money really taken (with discounts, tips and refunds) is under Day close and Reports.</Note>
          <div className="row"><Search value={search} onChange={setSearch} placeholder="Order number or customer" />
            <select aria-label="Status" style={{ width: "auto" }} value={status} onChange={(e) => setStatus(e.target.value)}><option value="">All statuses</option>{["PENDING", "CONFIRMED", "READY", "OUT_FOR_DELIVERY", "COMPLETED", "REJECTED", "CANCELLED"].map((s, i) => <option key={s} value={s}>{["New", "Cooking", "Ready", "Out for delivery", "Completed", "Rejected", "Cancelled"][i]}</option>)}</select>
            <select aria-label="Type" style={{ width: "auto" }} value={type} onChange={(e) => setType(e.target.value)}><option value="">All types</option>{Object.entries(TYPE).map(([k, [t]]) => <option key={k} value={k}>{t}</option>)}</select></div>
          <Table rows={rows} empty={d.rows.length ? "No order matches." : "No orders yet today."} onRow={(o) => setOpen(o.no)} columns={[{ key: "no", label: "Order", show: (o) => <button type="button" className="link-btn">{short(o.no)}</button> }, { key: "created_at", label: "Time", show: (o) => clock(o.created_at) },
            { key: "customer", label: "Customer" }, { key: "type", label: "Type", show: (o) => TYPE[typeOf(o)]?.[0] }, { key: "status", label: "Status", show: (o) => <Pill tone={STATUS_TONE[o.status]}>{o.status_text}</Pill> },
            { key: "payment", label: "Payment" }, { key: "source", label: "From", show: (o) => SOURCE[o.source] ?? o.source }, { key: "total", label: "Total", right: true, show: (o) => pkr(o.total) }]} />
          {one && <Dialog title={one.no} onClose={() => setOpen(null)}><OrderCard o={one} top={<Pill tone={STATUS_TONE[one.status]}>{one.status_text}</Pill>} /></Dialog>}
        </Page>
      );
    }}</Loaded>
  );
}
