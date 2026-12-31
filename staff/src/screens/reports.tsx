// Reports, dish pairings, and Ask AI.
import { useRef, useState, type ReactNode } from "react";
import { call, type Row } from "../api";
import { download } from "../device";
import { day, nice, num, pkr, plural, today, weekday, when } from "../format";
import { useAct, useMay, useScreen, useShared } from "../state";
import { Bars, Button, Card, Field, Loaded, Note, Page, Pill, Share, Shares, Stat, Table, Tabs } from "../ui";

const GROUPS: [string, string[]][] = [["Sales", ["sales", "items", "slow_items", "orders", "busy"]], ["Control", ["approvals", "days", "staff", "reservations"]], ["Stock", ["stock", "wastage", "purchases", "usage", "food_cost"]]];
const TOTALS: Row = { gift: "Gift cards used", net_sales: "Net sales", bills_paid: "Bills paid", average_bill: "Average bill", items_sold: "Dishes sold", different_items: "Different dishes", dishes_on_menu: "Dishes on the menu", not_sold: "Not sold at all", sold_1_to_2: "Sold only 1 or 2", guests_seated: "Guests seated", covers: "Guests seated", no_show_rate_percent: "No-show %", over_short: "Over or short", days_not_balanced: "Days not balanced", people: "People", amount_taken: "Money taken", wastage_value: "Wastage", corrections_value: "Corrections", open_orders_value: "Still to arrive", cost_of_sales: "Ingredients used", food_cost_percent: "Food cost %", average_food_cost_percent: "Average food cost %", above_35_percent: "Dishes above 35%", points: "Points used" };
const MONEY = /sales|value|total|revenue|bill$|tips$|discounts$|refunds$|to_bank|amount|cost$|over_short|price/;
const NOTES: Row = { sales: "A payment counts on the day it was taken, a refund on the day it was given. Tips are separate: they belong to the staff.", items: "Orders that were completed or paid, before bill discounts.", slow_items: "Dishes customers can order that sold the least, zero first.", busy: "Orders by the hour they were placed, and guests by booking time.", orders: "Prep time = accepted to ready. Accept time = placed to accepted. Delivery time = sent out to delivered.", reservations: "No-show % = no-shows out of bookings whose time has passed.", approvals: "Every discount and void, who did it and who approved it.", days: "Over or short = counted minus expected cash at day close.", staff: "Payments and approvals from the bills; actions from the activity log.", stock: "Stock right now. The dates are not used.", wastage: "Wastage, corrections and stock-count differences. Minus = stock lost.", purchases: "Deliveries in these dates, and what open orders still have to bring.", usage: "Food cost % = ingredients used by completed orders / net sales.", food_cost: "Recipe cost at today's prices against the selling price. Restaurants usually aim for about 28 to 35%." };
const EXTRA: [string, string][] = [["reasons", "Why orders were rejected or cancelled"], ["sources", "Where they came from"], ["by_approver", "Per approver"], ["by_reason", "Wastage by reason"], ["by_supplier", "Per supplier"], ["by_weekday", "Per day of the week"]];

const cell = (v: unknown): ReactNode => (v === null || v === undefined || v === "" ? "–" : typeof v === "number" ? num(v) : typeof v === "boolean" ? (v ? "Yes" : "No") : /^\d{4}-\d\d-\d\dT/.test(String(v)) ? when(String(v)) : /^\d{4}-\d\d-\d\d$/.test(String(v)) ? day(String(v)) : String(v));
const AnyTable = ({ rows }: { rows: Row[] }) => { const keys = [...new Set(rows.flatMap((r) => Object.keys(r)))]; return <Table rows={rows.map((r) => ({ ...r, id: undefined }))} columns={keys.map((k) => ({ key: k, label: nice(k), right: typeof rows.find((r) => r[k] !== null)?.[k] === "number", show: (r) => cell(r[k]) }))} />; };
/** "Up 8% on 11 to 17 Dec": this period against the same number of days just before it. */
function Against({ now, before }: { now: number; before: number }) {
  if (!before) return <>{now ? "No earlier sales to compare" : "No change"}</>;
  const p = Math.round(((now - before) / Math.abs(before)) * 100);
  return p ? <span className={p > 0 ? "ok-text" : "bad-text"}>{p > 0 ? "▲ Up" : "▼ Down"} {num(Math.abs(p))}%</span> : <>No change</>;
}
const shown = (key: string, v: unknown): ReactNode => (typeof v === "number" ? (MONEY.test(key) && !/percent/.test(key) ? pkr(v) : num(v)) : cell(v));

/** Sales by day: the total, a bar for each day, how people ordered and what earned the most. */
function SalesReport({ d }: { d: Row }) {
  const t = d.totals, best = t.best_day, first = d.by_type?.[0]?.net_sales || 1;
  return (<>
    <div className="flow">
      <section className="card hero"><h2>Net sales</h2><strong>{pkr(t.net_sales)}</strong>{d.before && <p><Against now={t.net_sales} before={d.before.totals.net_sales} /></p>}
        <dl><div><dt>Bills paid</dt><dd>{num(t.bills_paid)}</dd></div><div><dt>Average bill</dt><dd>{pkr(t.average_bill)}</dd></div>{best && d.rows.length > 1 && <div><dt>Best day</dt><dd>{weekday(best, true)}, {day(best).replace(/ \d+$/, "")}</dd></div>}</dl></section>
      {d.rows.length > 1 && <div className="wide"><Card><h3>Sales each day (PKR)</h3><Bars money label="Net sales per day" rows={d.rows.map((r: Row) => [d.rows.length > 7 ? r.date.slice(8) : r.date === today() ? "Today" : weekday(r.date), r.net_sales])} /></Card></div>}
    </div>
    {d.before && <p className="muted small">Up or down compares with {d.before.from === d.before.to ? day(d.before.from) : `${day(d.before.from)} to ${day(d.before.to)}`}.{d.still_open && " Today is not finished yet, so it can look lower than it will be."}</p>}
    <div className="flow">
      {d.by_type?.length > 0 && <Card><h3>How people ordered</h3><Shares>{d.by_type.map((x: Row, i: number) => <Share key={x.type} n={i} name={x.type} note={`${t.net_sales > 0 ? Math.round((x.net_sales / t.net_sales) * 100) : 0}%, ${plural(x.bills_paid, "bill")}`} value={pkr(x.net_sales)} part={x.net_sales / first} />)}</Shares></Card>}
      {d.top?.length > 0 && <Card><h3>Dishes that earned the most</h3><ol className="ranking">{d.top.map((x: Row) => <li key={x.item}><b>{x.item}</b><span className="muted">{num(x.qty)} sold</span><span className="amount">{pkr(x.revenue)}</span></li>)}</ol></Card>}
    </div>
    <div className="grid four stats">{["cash", "card", "online", "foodpanda", "gift", "refunds", "tips", "discounts", "points"].map((k) => <Stat key={k} label={TOTALS[k] ?? nice(k)} value={k === "points" ? num(t[k]) : pkr(t[k])} />)}</div>
  </>);
}

export function Reports() {
  const { me, branch } = useShared(), { act, busy } = useAct();
  const [name, setName] = useState("sales"), [span, setSpan] = useState("7"), [from, setFrom] = useState(today(-6)), [to, setTo] = useState(today()), [scope, setScope] = useState("this");
  const pick = (v: string) => { setSpan(v); if (v !== "custom") { setFrom(today(1 - Number(v))); setTo(today()); } };
  const screen = useScreen("reports", { name, from, to, scope });
  const save = async (d: Row) => { const r = await act("csv", { rows: d.rows }); if (r) download(`${name}_${d.from}_${d.to}.csv`, r.csv); };
  return (
    <Page actions={<Button icon="file" busy={!!busy} disabled={!screen.data?.rows.length} onClick={() => screen.data && save(screen.data)}>Download</Button>}>
      <div className="filters">
        {screen.data && <Field label="Report"><select value={name} onChange={(e) => setName(e.target.value)}>{GROUPS.map(([g, list]) => <optgroup key={g} label={g}>{list.filter((k) => screen.data!.names[k]).map((k) => <option key={k} value={k}>{screen.data!.names[k]}</option>)}</optgroup>)}</select></Field>}
        <Tabs label="Dates" value={span} onChange={pick} options={[["1", "Today"], ["7", "7 days"], ["30", "30 days"], ["custom", "Choose days"]]} />
        {me.user.all_branches && me.branches.length > 1 && <Tabs label="Branches" value={scope} onChange={setScope} options={[["this", "This branch"], ["all", "All branches"]]} />}
        {span === "custom" && <div className="row"><input type="date" aria-label="From" style={{ width: "auto" }} value={from} max={to} onChange={(e) => e.target.value && setFrom(e.target.value)} /><span>to</span><input type="date" aria-label="To" style={{ width: "auto" }} value={to} min={from} max={today()} onChange={(e) => e.target.value && setTo(e.target.value)} /></div>}</div>
      <Loaded of={screen}>{(d) => (
        <section className="stack" aria-busy={screen.busy} aria-label={d.names[name]}>
          <p className="muted">{day(from)} to {day(to)}, {scope === "all" ? "all branches" : branch.name}. {NOTES[name]}</p>
          {name === "sales" && d.by_type ? <SalesReport d={d} />
            : <div className="grid four stats">{Object.entries(d.totals as Row).filter(([, v]) => typeof v !== "object" || v === null).map(([k, v]) => <Stat key={k} label={TOTALS[k] ?? nice(k)} value={shown(k, v)} />)}</div>}
          {name === "busy" && d.rows.length > 0 && d.rows[0].hour !== undefined && <Card><h3>Orders per hour</h3><Bars label="Orders per hour" rows={d.rows.map((r: Row) => [String(r.hour).slice(0, 5), r.orders])} /></Card>}
          {name === "sales" ? <details><summary>Every day in a table</summary><AnyTable rows={d.rows} /></details> : d.rows.length ? <AnyTable rows={d.rows} /> : <p className="card muted">Nothing in these dates.</p>}
          {EXTRA.filter(([k]) => d[k]?.length).map(([k, title]) => <section key={k} className="stack"><h3>{title}</h3><AnyTable rows={d[k]} /></section>)}
        </section>)}</Loaded>
    </Page>
  );
}

export function Pairings() {
  const screen = useScreen("pairings"), { act, busy } = useAct(), { go } = useShared(), may = useMay();
  const save = async (all: Row[]) => { const rows = all.map(({ ids, ...r }) => r); const r = await act("csv", { rows }); if (r) download(`pairings_${today()}.csv`, r.csv); };
  return (
    <Page sub="Dishes customers order together at this branch. The app suggests them; use them for deals too." actions={<Button busy={busy === "pairings.count"} onClick={() => act("pairings.count")}>Count again</Button>}>
      <Loaded of={screen}>{(d) => (<>
        <div className="grid three stats"><Stat label="Orders counted" value={num(d.orders)} note={`Last ${d.days} days`} /><Stat label="Pairs found" value={num(d.pairs)} /><Stat label="Counted" value={when(d.at)} /></div>
        {!d.on ? <Note tone="warn">Pairings are switched off (PAIRINGS_ENABLED): the app suggests best sellers.</Note> : !d.enough && <Note>Not enough orders yet: {d.orders} of {d.needed}. Until then the app suggests best sellers.</Note>}
        {d.rows.length ? <><div className="stack">{d.rows.map((r: Row, i: number) => <Card key={i}><div className="row"><Pill>{i + 1}</Pill><div className="grow" style={{ minWidth: 200 }}><b>{r.dish} + {r.goes_with}</b><p className="muted small">Ordered together {num(r.orders_together)} times ({num(r.share_pct)}% of {r.dish} orders, {num(r.reverse_pct)}% the other way)</p></div>{may("store.manage") && <Button icon="add" onClick={() => go(`deals/${r.ids.join("+")}`)}>Create deal</Button>}</div></Card>)}</div><Button icon="file" onClick={() => save(d.rows)}>Download</Button></> : <p className="card muted">No dishes were ordered together at least {d.min_together} times yet.</p>}</>)}</Loaded>
    </Page>
  );
}

const EXAMPLES = ["What is happening right now?", "How did we do this week vs last week?", "What should I reorder before Friday?", "Why was cash short yesterday?", "Which dishes are not selling this month?", "What are our busiest hours?", "Kal PECHS ki sale kitni thi?"];
function Vote({ a }: { a: Row }) {
  const { act, busy } = useAct(), [said, setSaid] = useState<boolean | null>(a.helpful ?? null);
  const say = async (helpful: boolean) => { if (await act("ask.vote", { id: a.id, helpful })) setSaid(helpful); };
  return <div className="row"><span className="muted small">Was this answer right?</span>{([[true, "Helpful"], [false, "Not helpful"]] as const).map(([v, t]) => <Button key={t} kind={said === v ? "main" : "plain"} aria-pressed={said === v} disabled={!!busy} onClick={() => say(v)}>{t}</Button>)}</div>;
}
interface Turn { q: string; a?: Row; error?: string }
export function AskAI() {
  const { branch, go } = useShared(), may = useMay(), [turns, setTurns] = useState<Turn[]>([]), [text, setText] = useState(""), [busy, setBusy] = useState(false), [left, setLeft] = useState<number | null>(null), old = useScreen("questions"), end = useRef<HTMLDivElement>(null);
  const ask = async (q: string) => {
    if (busy || !q.trim()) return;
    setBusy(true); setText(""); setTurns((t) => [...t, { q }]);
    const history = turns.filter((t) => t.a && !t.a.error).slice(-10).map((t) => ({ question: t.q.slice(0, 2000), answer: String(t.a!.answer).slice(0, 4000) || "-" }));
    let done: Turn;
    try { const a = await call("/assistant/ask", { question: q, branch_id: branch.id, history }); setLeft(a.questions_left); done = { q, a }; void old.reload(); } catch (e) { done = { q, error: (e as Error).message }; }
    setTurns((t) => [...t.slice(0, -1), done]); setBusy(false);
    setTimeout(() => end.current?.scrollIntoView({ behavior: "smooth", block: "end" }), 60);
  };
  return (
    <Page sub="Ask about sales, orders, bookings, cash, staff or stock, in English or Roman Urdu" actions={<>{left !== null && <Pill>Questions left today: {left}</Pill>}<Button icon="chat" disabled={!turns.length || busy} onClick={() => setTurns([])}>New chat</Button></>}>
      {!turns.length && <Card><b>Example questions</b><div className="buttons" style={{ justifyContent: "flex-start" }}>{EXAMPLES.map((q) => <Button key={q} style={{ flex: "0 1 auto" }} onClick={() => ask(q)}>{q}</Button>)}</div><p className="muted small">It only reads the data your role can see. It can prepare draft purchase orders, but never approves, sends or pays anything.</p></Card>}
      {!turns.length && old.data && old.data.rows.length > 0 && <Card><h3>Your last questions</h3><p className="muted small">Open one to read its answer again; the numbers are from that time. Only you see this list.</p><div className="list">{old.data.rows.map((r: Row) => <button key={r.id} type="button" className="list-row" onClick={() => setTurns([{ q: r.question, a: r }])}><span>{r.question}</span><small className="muted" style={{ whiteSpace: "nowrap" }}>{when(r.at)}</small></button>)}</div></Card>}
      <div className="talk" style={{ maxHeight: "none" }} aria-live="polite">{turns.map((t, i) => <div key={i} style={{ gap: 12, width: "100%" }}><div className="me" style={{ width: "100%", display: "flex", flexDirection: "column" }}><div className="bubble">{t.q}</div></div>
        {t.error ? <Note tone="bad">{t.error}</Note> : !t.a ? <p className="muted">Looking it up…</p> : <Card style={{ width: "100%" }}><p style={{ whiteSpace: "pre-wrap" }}>{String(t.a.answer).replace(/\*\*/g, "")}</p>{t.a.at && <p className="muted small">Answered {when(t.a.at)}{t.a.looked_at?.length > 0 && ` from: ${t.a.looked_at.join(", ")}`}. Ask again for today's numbers.</p>}
          {t.a.drafts?.length > 0 && <Note tone="ok">Draft purchase orders made: {t.a.drafts.join(", ")}. They are not approved or sent. {may("purchasing.manage") && <button type="button" className="link-btn" onClick={() => go("purchasing")}>Check them</button>}</Note>}
          {t.a.unchecked_numbers?.length > 0 && <Note tone="warn">These numbers were not found in what was looked up: {t.a.unchecked_numbers.join(", ")}. Check them under Reports first.</Note>}
          {t.a.lookups?.length > 0 && <details><summary>What was looked up ({t.a.lookups.length})</summary><div className="stack">{t.a.lookups.map((l: Row, j: number) => { const [x, y] = l.chart ?? []; return <section key={j} className="stack"><div><b>{l.title}</b><p className="muted small">{l.source}</p></div>{x && l.rows.length > 1 && l.rows.every((r: Row) => typeof r[y] === "number") && <Bars label={l.title} money rows={l.rows.slice(0, 31).map((r: Row) => [String(r[x]).slice(-12), r[y]])} />}{l.rows.length ? <AnyTable rows={l.rows} /> : <p className="muted">No rows.</p>}</section>; })}</div></details>}
          {t.a.id && <Vote key={t.a.id} a={t.a} />}</Card>}</div>)}<div ref={end} /></div>
      <form className="row" onSubmit={(e) => { e.preventDefault(); void ask(text); }}><input type="text" aria-label="Your question" style={{ flex: "1 1 220px", width: "auto" }} maxLength={2000} placeholder="Ask about sales, stock, wastage…" value={text} onChange={(e) => setText(e.target.value)} /><Button type="submit" kind="main" icon="send" busy={busy} disabled={!text.trim()}>Ask</Button></form>
    </Page>
  );
}
