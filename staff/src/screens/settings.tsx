// Store settings: menu, deals, opening hours, delivery areas and printing.
import { useState } from "react";
import type { Row } from "../api";
import { download } from "../device";
import { clock, day, pkr, plural, today, when } from "../format";
import { useAct, useScreen, useShared } from "../state";
import { Button, Card, Check, Dialog, Loaded, Many, More, Note, Num, Page, Pill, Search, Select, Table, Tabs, Text, Toggle, useForm } from "../ui";


// ---------------------------------------------------------------- Menu
export function Menu() {
  const screen = useScreen("menu"), { act, busy } = useAct(), [show, setShow] = useState<"sale" | "soon">("sale"), [search, setSearch] = useState(""), [category, setCategory] = useState(""), [id, setId] = useState<string | null>(null), { branch } = useShared();
  return (
    <Page sub={`Prices and dishes on sale at ${branch.name}`}>
      <Loaded of={screen}>{(d) => {
        const w = search.trim().toLowerCase(), all = d.dishes.filter((r: Row) => r.draft === (show === "soon")), one = d.dishes.find((r: Row) => r.id === id);
        const rows = all.filter((r: Row) => (!category || r.category === category) && (!w || `${r.name} ${r.category}`.toLowerCase().includes(w))), n = (draft: boolean) => d.dishes.filter((r: Row) => r.draft === draft).length;
        return (<>
          <Tabs label="Which dishes" value={show} onChange={(v) => { setShow(v); setCategory(""); }} options={[["sale", "On the menu", n(false)], ["soon", "Coming soon", n(true)]]} />
          {show === "soon" && <Card><Toggle label="Show Coming soon dishes to customers" hint="On the website, in the app, on WhatsApp and in the AI chat. They can see these dishes but can't order them. Takes up to 30 seconds." on={d.show_soon} disabled={!!busy} onChange={(on) => act("menu.soon", { on })} /></Card>}
          <div className="row"><Search value={search} onChange={setSearch} placeholder="Search dish or category" /><select aria-label="Category" style={{ width: "auto", maxWidth: "100%" }} value={category} onChange={(e) => setCategory(e.target.value)}><option value="">All categories</option>{[...new Set(all.map((r: Row) => r.category as string))].map((c) => <option key={c as string}>{c as string}</option>)}</select></div>
          <Table rows={rows} empty={all.length ? "No dish matches." : "No dishes here."} columns={[{ key: "name", label: "Dish", show: (r) => <>{r.name}{r.special && <> <Pill tone="warn">Chef's Special</Pill></>}{r.veg === "yes" && <> <Pill tone="ok">Veg</Pill></>}{r.sizes.length > 1 && <small className="muted"><br />{plural(r.sizes.filter((s: Row) => s.on).length, "size")} of {r.sizes.length} on sale</small>}</> }, { key: "category", label: "Category" }, { key: "price", label: "Price", right: true, show: (r) => (r.price ? pkr(r.price) : "–") },
            show === "soon" ? { key: "recipe", label: "Recipe", show: (r) => (r.recipe ? <Pill tone="ok">Ready</Pill> : <Pill tone="warn">Missing</Pill>) } : { key: "on", label: "On sale", show: (r) => <span className="row"><input type="checkbox" role="switch" aria-label={`${r.name} on sale`} checked={r.on} disabled={!!busy} onChange={(e) => act("dish.switch", { id: r.id, on: e.target.checked, without_recipe: true }, r.id)} /><span className={r.on ? "" : "bad-text"}>{r.on ? "On" : "Off"}</span></span> },
            { key: "do", label: "", right: true, show: (r) => <Button aria-label={`Change ${r.name}`} onClick={() => setId(r.id)}>{show === "soon" ? "Put on sale" : "Change"}</Button> }]} />
          {one && <Dish key={one.id} r={one} d={d} onClose={() => setId(null)} />}</>); }}</Loaded>
    </Page>
  );
}
function Dish({ r, d, onClose }: { r: Row; d: Row; onClose: () => void }) {
  const { act, busy } = useAct(), { branch } = useShared(), others = d.branches.filter((b: Row) => b.id !== branch.id && b.id in r.prices), many = d.all_branches && others.length > 0;
  const [price, setPrice] = useState(String(r.price ?? "")), [every, setEvery] = useState(false), [everyOn, setEveryOn] = useState(false), [plain, setPlain] = useState(false);
  return (
    <Dialog title={r.name} onClose={onClose}>
      <p className="muted small">{r.category}{others.length > 0 && ` · ${others.map((b: Row) => `${b.name}: ${r.prices[b.id] ? pkr(r.prices[b.id]) : "no price"}`).join(" · ")}`}</p>
      <section className="card soft"><h3>Price</h3><Num label={`Price at ${branch.name} (PKR)`} value={price} onChange={setPrice} />
        {many && <Check label="The same price at every branch" on={every} onChange={setEvery} />}
        <Button kind={r.draft ? "plain" : "main"} busy={busy === "dish.price"} disabled={!Number(price) || (Number(price) === r.price && !every)} onClick={() => act("dish.price", { id: r.id, price: Number(price), everywhere: every })}>Save price</Button>
        <p className="muted small">New orders cost the new price. Orders already placed keep theirs.</p></section>
      <section className="card soft"><h3>Labels</h3><Toggle label="Chef's Special" hint="A label on the dish, and a filter in the menu." on={r.special} disabled={!d.all_branches || !!busy} onChange={(special) => act("dish.marks", { id: r.id, special })} />
        <Select label="Vegetarian" disabled={!d.all_branches || !!busy} value={r.veg} onChange={(veg) => act("dish.marks", { id: r.id, veg })} options={[["", "Not checked (no mark)"], ["yes", "Yes, show the green Veg mark"], ["no", "No, it has meat, chicken or fish"]]} />
        <p className="muted small">Choose Yes only after you checked the recipe, the stock and the frying oil. Guests who eat no meat trust this mark. Labels count at every branch.{!d.all_branches && " Only somebody who works at all branches can change them."}</p></section>
      {r.sizes.length > 1 && <section className="card soft"><h3>Sizes</h3><p className="muted small">Sizes are the same at every branch. The normal size costs the price above.{!d.all_branches && " Only somebody who works at all branches can change them."}</p>{r.sizes.map((s: Row) => <Size key={`${s.id}${s.price}${s.on}`} dish={r.id} s={s} locked={!d.all_branches} />)}</section>}
      <section className="card soft"><h3>{r.draft ? "Put this dish on sale" : r.on ? "Customers can order this dish" : "This dish is switched off"}</h3>
        {!r.recipe && (r.draft ? <><Note tone="warn">There is no recipe for this dish yet. The stock will not go down when it is sold, and the app can't see when it runs out.</Note><Check label="Sell it without a recipe" on={plain} onChange={setPlain} /></> : <p className="muted small">No recipe: the stock does not go down when it is sold.</p>)}
        <p className="muted small">{r.on ? "Switched off, customers still see it as “Not available right now” but can't order it. The AI says the same." : "Customers can order it within 30 seconds."}</p>
        {many && <Check label="Do this at every branch" on={everyOn} onChange={setEveryOn} />}
        <Button kind={r.on ? "danger" : "main"} busy={busy === "dish.switch"} disabled={r.draft && !r.recipe && !plain} onClick={async () => { if (await act("dish.switch", { id: r.id, on: !r.on, everywhere: everyOn, without_recipe: plain || !r.draft })) onClose(); }}>{r.on ? "Switch off" : r.draft ? "Put on sale" : "Switch on"}</Button></section>
    </Dialog>
  );
}
function Size({ dish, s, locked }: { dish: string; s: Row; locked: boolean }) {
  const { act, busy } = useAct(), [price, setPrice] = useState(String(s.price ?? ""));
  return (
    <div className="stack" style={{ gap: 8 }}><Toggle label={s.name} hint={s.normal ? `${pkr(s.price)} · normal size` : undefined} on={s.on} disabled={locked || !!busy} onChange={(on) => act("dish.size", { id: dish, size: s.id, on })} />
      {!s.normal && !locked && <div className="row end"><div style={{ flex: "1 1 140px" }}><Num label={`Price of ${s.name} (PKR)`} value={price} onChange={setPrice} /></div><Button busy={!!busy} disabled={!Number(price) || Number(price) === s.price} onClick={() => act("dish.size", { id: dish, size: s.id, price: Number(price) })}>Save</Button></div>}</div>
  );
}

// ---------------------------------------------------------------- Deals
export function Deals({ part }: { part: string }) {
  const screen = useScreen("deals"), { act, busy } = useAct(), [show, setShow] = useState("All"), [edit, setEdit] = useState<Row | null>(null), [gone, setGone] = useState<Row | null>(null), { go } = useShared();
  return (
    <Page sub="Only approved deals can be ordered, and only when every dish in them can be" actions={<><Button kind="main" icon="add" onClick={() => setEdit({})}>New deal</Button></>}>
      <Loaded of={screen}>{(d) => (<>
        {d.rows.filter((r: Row) => r.normal && r.price > r.normal).map((r: Row) => <Note key={r.id} tone="warn">{r.name} costs {pkr(r.price - r.normal)} more than its dishes bought one by one. <button type="button" className="link-btn" onClick={() => setEdit(r)}>Review</button></Note>)}
        <Tabs label="Show" value={show} onChange={setShow} options={[["All", "All", d.rows.length], ...d.statuses.map((s: string) => [s, s, d.rows.filter((r: Row) => r.status === s).length] as [string, string, number])]} />
        <Table rows={d.rows.filter((r: Row) => show === "All" || r.status === show)} empty="No deals here." columns={[{ key: "name", label: "Deal", show: (r) => <>{r.name}{r.when && <small className="muted"><br />{r.when}</small>}</> }, { key: "price", label: "Deal price", right: true, show: (r) => pkr(r.price) }, { key: "normal", label: "Dishes alone", right: true, show: (r) => pkr(r.normal) },
          { key: "saves", label: "Customer saves", show: (r) => (r.normal > r.price ? <span className="ok-text">{pkr(r.normal - r.price)} ({Math.round(((r.normal - r.price) / r.normal) * 100)}%)</span> : <span className="bad-text">Nothing</span>) }, { key: "status", label: "Status", show: (r) => <Pill tone={/approved/i.test(r.status) ? "ok" : "warn"}>{r.status}</Pill> },
          { key: "can_order", label: "Can be ordered now", show: (r) => (r.can_order ? "Yes" : `No: ${r.why_not}`) }, { key: "sold", label: "Sold in 30 days", right: true },
          { key: "do", label: "", right: true, show: (r) => <More label={`More for ${r.name}`} items={[["Change this deal", () => setEdit(r)], ...d.statuses.filter((s: string) => s !== r.status).map((s: string) => [/approved/i.test(s) ? "Approve (on offer)" : /paused/i.test(s) ? "Pause" : `Back to ${s.toLowerCase()}`, () => { void act("deal.status", { id: r.id, status: s }); }] as [string, () => void]), ["Delete", () => setGone(r)]]} /> }]} />
        {edit && <DealForm key={edit.id ?? "new"} r={edit} d={d} onClose={() => setEdit(null)} />}
        {part && !edit && <DealForm key={part} r={fromPair(part, d)} d={d} onClose={() => go("deals")} />}
        {gone && <Dialog title={`Delete ${gone.name}?`} onClose={() => setGone(null)}><p>Customers can no longer order it. This cannot be undone; pausing it can.</p><div className="buttons"><Button onClick={() => setGone(null)}>Keep it</Button><Button kind="danger" busy={!!busy} onClick={async () => { if (await act("deal.delete", { id: gone.id })) setGone(null); }}>Delete deal</Button></div></Dialog>}</>)}</Loaded>
    </Page>
  );
}
/** #/deals/MENU001+MENU029 (the button under Pairings) opens a new deal with these dishes in it. */
const fromPair = (part: string, d: Row): Row => { const dishes = part.split("+").map((id) => d.dishes.find((x: Row) => x.id === id)).filter(Boolean); return { name: dishes.map((x) => x.name).join(" + ").slice(0, 60), items: dishes.map((x) => ({ menu_id: x.id, qty: 1 })) }; };
function DealForm({ r, d, onClose }: { r: Row; d: Row; onClose: () => void }) {
  const { act, busy } = useAct(), dishes: [string, string][] = d.dishes.map((x: Row) => [x.id, x.name]), nameOf = Object.fromEntries(dishes), [start = "", end = ""] = String(r.window ?? "").includes("-") ? r.window.split("-").map((x: string) => x.trim()) : [];
  const listed = String(r.branches ?? "Both"), every = /^(both|all)?$/i.test(listed);
  const [f, set] = useForm({ name: r.name ?? "", price: String(r.price ?? ""), description: r.description ?? "", items: (r.items?.length ? r.items : [{ menu_id: "", qty: 1 }]) as Row[], groups: [0, 1].map((i) => r.groups?.[i] ?? { label: "", qty: 1, options: [] }) as Row[],
    branches: (every ? d.branches : d.branches.filter((b: string) => listed.toLowerCase().split(",").map((x) => x.trim()).includes(b.toLowerCase()))) as string[], days: (r.days ?? []) as string[], start, end, valid_until: r.valid_until ?? "", status: r.status ?? "Draft" });
  const item = (i: number, x: Row) => set("items")(f.items.map((o, j) => (j === i ? { ...o, ...x } : o))), group = (i: number, x: Row) => set("groups")(f.groups.map((o, j) => (j === i ? { ...o, ...x } : o)));
  const alone = f.items.reduce((s, i) => s + (d.dishes.find((x: Row) => x.id === i.menu_id)?.price ?? 0) * (Number(i.qty) || 0), 0), saves = alone - Number(f.price), chooses = f.groups.some((g) => g.options.length);
  const save = async () => { const all = !f.branches.length || f.branches.length === d.branches.length; if (await act("deal.save", { ...f, id: r.id, price: Number(f.price), branches: all ? "Both" : f.branches.join(", ") })) onClose(); };
  return (
    <Dialog title={r.id ? `Change ${r.name}` : "New deal"} onClose={onClose} wide>
      <div className="row two"><Text label="Name" value={f.name} onChange={set("name")} maxLength={60} /><Num label="Deal price (PKR)" value={f.price} onChange={set("price")} /></div>
      <Text label="Description (customers see it)" value={f.description} onChange={set("description")} maxLength={200} />
      <h3>Always in the deal</h3>{f.items.map((x, i) => <div key={i} className="row end"><div style={{ flex: "1 1 200px" }}><Select label="Dish" value={x.menu_id} onChange={(v) => item(i, { menu_id: v })} options={[["", "Choose…"], ...dishes]} /></div><div style={{ flex: "0 0 90px" }}><Num label="How many" min={1} max={20} step={1} value={x.qty} onChange={(v) => item(i, { qty: Number(v) || 1 })} /></div><Button icon="close" aria-label="Take this dish out" onClick={() => set("items")(f.items.filter((_, j) => j !== i))} /></div>)}
      <Button icon="add" onClick={() => set("items")([...f.items, { menu_id: "", qty: 1 }])}>Add a dish</Button>
      {alone > 0 && <Note tone={Number(f.price) && saves <= 0 && !chooses ? "warn" : "info"}>These dishes cost {pkr(alone)} one by one{chooses && " (without what the customer chooses)"}. {!Number(f.price) ? "Choose a lower price for the deal." : saves > 0 ? `The customer saves ${pkr(saves)} (${Math.round((saves / alone) * 100)}%).` : !chooses && "The deal is not cheaper."}</Note>}
      <details open={f.groups.some((g) => g.options.length)}><summary>The customer chooses (for example which drink)</summary><div className="stack">{f.groups.map((g, i) => <div key={i} className="card soft"><div className="row two"><Text label={`Choice ${i + 1}`} value={g.label} onChange={(v) => group(i, { label: v })} placeholder="Drink" /><Num label="How many" min={1} max={20} step={1} value={g.qty} onChange={(v) => group(i, { qty: Number(v) || 1 })} /></div>
        <div className="pills">{g.options.map((o: string) => <Pill key={o}>{nameOf[o] ?? o}<button type="button" className="link-btn" style={{ padding: 0, minHeight: 0 }} aria-label={`Take ${nameOf[o]} out`} onClick={() => group(i, { options: g.options.filter((y: string) => y !== o) })}>×</button></Pill>)}</div>
        <Select label="Add an option" value="" onChange={(v) => v && !g.options.includes(v) && group(i, { options: [...g.options, v] })} options={[["", "Choose a dish…"], ...dishes]} /></div>)}</div></details>
      <Many label="Branches" value={f.branches} onChange={set("branches")} options={d.branches.map((b: string) => [b, b])} /><Many label="Days (none = every day)" value={f.days} onChange={set("days")} options={Object.entries(d.days) as [string, string][]} />
      <div className="row three"><Text label="From (optional)" type="time" value={f.start} onChange={set("start")} /><Text label="To (optional)" type="time" value={f.end} onChange={set("end")} /><Text label="Last day (optional)" type="date" value={f.valid_until} onChange={set("valid_until")} /></div>
      <Select label="Status" value={f.status} onChange={set("status")} options={d.statuses} /><Button kind="main" busy={!!busy} disabled={!f.name.trim() || !Number(f.price)} onClick={save}>Save deal</Button>
    </Dialog>
  );
}

// ---------------------------------------------------------------- Opening hours
export function Hours() {
  const screen = useScreen("hours", {}, 30), { act, busy } = useAct(), [f, set] = useForm({ minutes: "30", reason: "" }), [date, setDate] = useState(today(1)), [why, setWhy] = useState("");
  return (
    <Page sub="When customers can order in the chat and the app">
      <Loaded of={screen}>{(d) => (<>
        <Card><div className="row between"><h2>{d.text}</h2><Pill tone={d.accepting ? "ok" : "bad"} icon={d.accepting ? "circle" : "pause"}>{d.accepting ? "Taking customer orders" : "Not taking orders"}</Pill></div><p className="muted small">{d.hours_text} Customers can order until {d.last_call} minutes before closing. Staff can always enter orders.</p></Card>
        <Card><h2>Pause customer orders</h2>{d.closed_now ? <><Note tone="warn" icon="pause">Paused until {clock(d.closed_now.until)}: {d.closed_now.reason} (by {d.closed_now.by || "staff"}).</Note><Button kind="main" icon="play" busy={!!busy} onClick={() => act("hours.open")}>Open again now</Button></>
          : <><p className="muted small">Stops customer orders at once, for a rush or a gas or power problem. It opens again by itself.</p><Tabs label="For how long" value={f.minutes} onChange={set("minutes")} options={[["30", "30 min"], ["60", "1 hour"], ["120", "2 hours"], ["240", "4 hours"], ["0", "Until 6 AM"]]} /><div className="row end"><div style={{ flex: "1 1 220px" }}><Text label="Reason (customers see it)" value={f.reason} onChange={set("reason")} maxLength={80} placeholder="Kitchen is very busy" /></div><Button icon="pause" busy={!!busy} onClick={async () => { if (await act("hours.close", { minutes: Number(f.minutes), reason: f.reason })) set("reason")(""); }}>Pause orders</Button></div></>}</Card>
        <Week key={JSON.stringify(d.week) + d.always_open} d={d} />
        <Card><h2>Closed dates</h2><div className="list">{d.closed_dates.map((x: Row) => <div key={x.date} className="list-row"><span><b>{day(x.date)}</b>{x.reason && <><br /><small className="muted">{x.reason}</small></>}</span><Button busy={!!busy} onClick={() => act("hours.remove_date", { date: x.date })}>Remove</Button></div>)}{!d.closed_dates.length && <p className="muted">No closed dates.</p>}</div>
          <div className="row end"><Text label="Date" type="date" min={today()} value={date} onChange={setDate} /><div style={{ flex: "1 1 200px" }}><Text label="Reason (optional)" value={why} onChange={setWhy} maxLength={60} placeholder="Eid" /></div><Button icon="add" busy={!!busy} onClick={async () => { if (await act("hours.add_date", { date, reason: why })) setWhy(""); }}>Add date</Button></div></Card></>)}</Loaded>
    </Page>
  );
}
function Week({ d }: { d: Row }) {
  const { act, busy } = useAct(), [always, setAlways] = useState<boolean>(d.always_open);
  const [week, setWeek] = useState<Row>(Object.fromEntries(d.days.map((x: string) => [x, { open: d.week[x]?.open ?? "12:00", close: d.week[x]?.close ?? "02:00", closed: !!d.week[x]?.closed }])));
  const edit = (x: string, y: Row) => setWeek({ ...week, [x]: { ...week[x], ...y } });
  return (
    <Card><h2>Weekly hours</h2><Toggle label="Open 24 hours, every day" on={always} onChange={setAlways} />
      {!always && <><p className="muted small">A closing time earlier than the opening time means after midnight (12:00 to 02:00).</p><div className="list">{d.days.map((x: string) => <div key={x} className="list-row" style={{ flexWrap: "wrap" }}><b style={{ flex: "1 0 100px" }}>{d.day_names[x] ?? x}</b>{!week[x].closed && <span className="row"><input type="time" style={{ width: 130 }} aria-label={`${d.day_names[x]} opens`} value={week[x].open} onChange={(e) => edit(x, { open: e.target.value })} />to<input type="time" style={{ width: 130 }} aria-label={`${d.day_names[x]} closes`} value={week[x].close} onChange={(e) => edit(x, { close: e.target.value })} /></span>}<Check label="Closed" on={week[x].closed} onChange={(v) => edit(x, { closed: v })} /></div>)}</div></>}
      <Button kind="main" busy={!!busy} onClick={() => act("hours.week", { always_open: always, week })}>Save weekly hours</Button></Card>
  );
}

// ---------------------------------------------------------------- Delivery areas
export function Areas() {
  const [ask, setAsk] = useState({ address: "", total: "1000" }), [sent, setSent] = useState<Row>({}), screen = useScreen("areas", sent), { act, busy } = useAct(), { branch, me } = useShared();
  const [only, setOnly] = useState<"all" | "check">("all"), [edit, setEdit] = useState<Row | null>(null), [gone, setGone] = useState<Row | null>(null), [file, setFile] = useState(false), [problems, setProblems] = useState<string[]>([]);
  const upload = async (f?: File) => { if (!f) return; const r = await act("zone.import", { text: await f.text() }); if (r) { setProblems(r.problems); if (!r.problems.length) setFile(false); } };
  return (
    <Page sub="Where this branch delivers, the fee and the time" actions={<><Button kind="main" icon="add" onClick={() => setEdit({})}>Add area</Button><More label="More for delivery areas" items={[["Download as a file (CSV)", async () => { const r = await act("zone.export"); if (r) download("delivery_areas.csv", r.csv); }], me.user.all_branches && ["Upload a file", () => { setProblems([]); setFile(true); }]]} /></>}>
      <Loaded of={screen}>{(d) => { const sample = d.rows.filter((r: Row) => r.sample).length; return (<>
        <Card><form className="row end" onSubmit={(e) => { e.preventDefault(); setSent(ask); }}><div style={{ flex: "2 1 220px" }}><Text label="Check an address" value={ask.address} onChange={(v) => setAsk({ ...ask, address: v })} placeholder="House 7, Block 13-D, Gulshan-e-Iqbal" /></div><div style={{ flex: "0 1 140px" }}><Num label="Order total (PKR)" value={ask.total} onChange={(v) => setAsk({ ...ask, total: v })} /></div><Button type="submit" icon="search">Check</Button></form>
          {d.check && (d.check.ok ? <Note tone={d.check.here ? "ok" : "warn"} icon="pin"><b>{d.check.area}</b>{!d.check.here && ` (from ${d.check.branch_name}, not this branch)`}: {d.check.free ? "free delivery" : `fee ${pkr(d.check.fee_pkr)}`}, about {d.check.eta_minutes} min.{d.check.short_for_min_pkr ? ` ${pkr(d.check.short_for_min_pkr)} below the minimum order.` : ""}</Note> : <Note tone="warn">{d.check.text}</Note>)}</Card>
        {sample > 0 && <><Note tone="warn">{sample} areas still have sample fees. Open each one, put in your real numbers and save: that marks it as checked.</Note><Tabs label="Show" value={only} onChange={setOnly} options={[["all", "All areas", d.rows.length], ["check", "Check these", sample]]} /></>}
        <Table rows={d.rows.filter((r: Row) => only === "all" || r.sample)} empty="No delivery areas yet: any address is taken and the fee is agreed by phone." columns={[{ key: "area", label: "Area", show: (r) => <>{r.area} {r.sample && <Pill tone="warn" icon="warn">Check this</Pill>}{r.aliases.length > 0 && <small className="muted"><br />Also: {r.aliases.join(", ")}</small>}</> }, { key: "fee", label: "Delivery fee", right: true, show: (r) => pkr(r.fee) }, { key: "min", label: "Min order", right: true, show: (r) => pkr(r.min) }, { key: "free", label: "Free from", right: true, show: (r) => (r.free === null ? "Never" : pkr(r.free)) }, { key: "eta", label: "Time", right: true, show: (r) => `${r.eta} min` },
          { key: "active", label: "Status", show: (r) => <label className="row"><input type="checkbox" role="switch" aria-label={`Deliver to ${r.area}`} checked={r.active} disabled={!!busy} onChange={(e) => act("zone.switch", { id: r.id, active: e.target.checked })} />{r.active ? "Delivering" : "Paused"}</label> }, { key: "do", label: "", right: true, show: (r) => <Button onClick={() => setEdit(r)}>Edit</Button> }]} />
        {edit && <AreaForm key={edit.id ?? "new"} r={edit} free={d.default_free} onClose={() => setEdit(null)} remove={() => { setGone(edit); setEdit(null); }} />}
        {gone && <Dialog title={`Remove ${gone.area}?`} onClose={() => setGone(null)}><p>{branch.name} no longer delivers there. To stop only for a while, pause it instead.</p><div className="buttons"><Button onClick={() => setGone(null)}>Keep it</Button><Button kind="danger" busy={!!busy} onClick={async () => { if (await act("zone.delete", { id: gone.id })) setGone(null); }}>Remove area</Button></div></Dialog>}
        {file && <Dialog title="Upload delivery areas" onClose={() => setFile(false)}><p className="muted small">A CSV file with the columns {d.columns.join(", ")}. A row with an existing branch and area changes that area. In Excel: File, Save As, CSV.</p><input type="file" accept=".csv,text/csv" aria-label="CSV file" onChange={(e) => { void upload(e.target.files?.[0]); e.target.value = ""; }} />{problems.map((p) => <Note key={p} tone="warn">{p}</Note>)}</Dialog>}</>); }}</Loaded>
    </Page>
  );
}
function AreaForm({ r, free, onClose, remove }: { r: Row; free: number | null; onClose: () => void; remove: () => void }) {
  const { act, busy } = useAct(), old = !!r.id, start = old ? r.free : free;
  const [f, set] = useForm({ area: r.area ?? "", aliases: (r.aliases ?? []).join(", "), fee: String(r.fee ?? 100), min: String(r.min ?? 0), eta: String(r.eta ?? 40), has: start !== null && start !== undefined, free: String(start ?? 2500), active: r.active ?? true });
  return (
    <Dialog title={old ? `Change ${r.area}` : "Add an area"} onClose={onClose}>
      <Text label="Area name" value={f.area} onChange={set("area")} maxLength={60} placeholder="Bahadurabad" /><Text label="Other spellings (comma between)" value={f.aliases} onChange={set("aliases")} hint="What customers type for this area, for example: bahadur abad" />
      <div className="row three"><Num label="Fee (PKR)" value={f.fee} onChange={set("fee")} /><Num label="Min order (PKR)" value={f.min} onChange={set("min")} /><Num label="Minutes" min={5} max={240} value={f.eta} onChange={set("eta")} /></div>
      <Check label="Free delivery from an order total" on={f.has} onChange={set("has")} />{f.has && <Num label="Free from (PKR)" value={f.free} onChange={set("free")} />}<Toggle label="Delivering now" on={f.active} onChange={set("active")} />
      <div className="buttons">{old && <Button kind="danger" icon="trash" onClick={remove}>Remove</Button>}<Button kind="main" busy={!!busy} disabled={!f.area.trim()} onClick={async () => { if (await act("zone.save", { id: r.id, area: f.area, aliases: f.aliases, fee: Number(f.fee), min: Number(f.min), eta: Number(f.eta), free: f.has ? Number(f.free) : null, active: f.active })) onClose(); }}>Save</Button></div>
    </Dialog>
  );
}

// ---------------------------------------------------------------- Printing
export function Printing() { const screen = useScreen("printing"); return <Loaded of={screen}>{(d) => <PrintForm key={d.updated_at ?? "new"} d={d} />}</Loaded>; }
const COUNT = ({ label, hint, value, max, onChange }: { label: string; hint: string; value: number; max: number; onChange: (v: number) => void }) => <div className="row between"><div><b>{label}</b><p className="muted small">{hint}</p></div><div className="row"><Button icon="minus" aria-label={`Fewer: ${label}`} disabled={value <= 1} onClick={() => onChange(value - 1)} /><b aria-live="polite">{value}</b><Button icon="add" aria-label={`More: ${label}`} disabled={value >= max} onClick={() => onChange(value + 1)} /></div></div>;
function PrintForm({ d }: { d: Row }) {
  const { act, busy } = useAct(), { say } = useShared(), [tab, setTab] = useState<"paper" | "bill" | "stations" | "test">("paper"), [f, set] = useForm<Row>(Object.fromEntries(["paper_mm", "kitchen_copies", "bill_copies", "auto_print_kitchen", "auto_print_bill", "menu_qr", "name", "address", "phone", "ntn", "footer", "stations"].map((k) => [k, d[k]])));
  const station = (i: number, x: Row) => set("stations")(f.stations.map((s: Row, j: number) => (j === i ? { ...s, ...x } : s)));
  const logo = (file?: File) => { if (!file) return; if (file.size > 2_000_000) return say("The picture is too big (2 MB at most).", "bad"); const r = new FileReader(); r.onload = () => void act("printing.logo", { image: String(r.result) }); r.readAsDataURL(file); };
  const line = (k: string, label: string) => <Text label={label} value={f[k] ?? ""} onChange={set(k)} maxLength={d.limits[k]} />;
  const link = `${location.origin}/#/kitchen-display?autoprint=1`, stations: string[] = (d.stations as Row[]).map((s) => s.name);
  return (
    <Page sub={d.updated_at ? `For this branch only. Last changed ${when(d.updated_at)} by ${d.updated_by || "?"}` : "For this branch only"} actions={tab !== "test" && <Button kind="main" busy={busy === "printing.save"} onClick={() => act("printing.save", f)}>Save settings</Button>}>
      <Tabs label="Part" value={tab} onChange={setTab} options={[["paper", "Paper and copies"], ["bill", "On the bill"], ["stations", "Kitchen stations"], ["test", "Test"]]} />
      <div className="grid two">
        {tab === "paper" && <Card><h2>Paper width</h2><Tabs label="Paper width" value={String(f.paper_mm)} onChange={(v) => set("paper_mm")(Number(v))} options={[["80", "80 mm (standard)"], ["58", "58 mm (small)"]]} /><hr /><COUNT label="Kitchen tickets" hint="For each order and station" value={f.kitchen_copies} max={3} onChange={set("kitchen_copies")} /><COUNT label="Bills" hint="2 = one for the customer, one for the shop" value={f.bill_copies} max={2} onChange={set("bill_copies")} /><hr />
          <Toggle label="Print kitchen tickets by themselves" hint="New kitchen screens start with this on; each screen can switch it off." on={f.auto_print_kitchen} onChange={set("auto_print_kitchen")} /><Toggle label="Print the bill when it is fully paid" hint="On the cashier's screen, after the last payment." on={f.auto_print_bill} onChange={set("auto_print_bill")} /></Card>}
        {tab === "bill" && <Card>{line("name", "Restaurant name")}{line("address", "Address")}{line("phone", "Phone")}{line("ntn", "NTN or tax number (optional)")}{line("footer", "Thank-you line")}<Toggle label="Menu QR on paid bills" hint="Guests scan it at home and order again in your app. It never prints next to the payment QR." on={f.menu_qr} onChange={set("menu_qr")} /><hr /><h3>Logo</h3><p className="muted small">Prints in black and white above the bill. A simple dark logo on white works best.</p>{d.logo && <><img alt="The saved logo" style={{ maxWidth: 160, alignSelf: "flex-start" }} src={`data:image/png;base64,${d.logo}`} /><Button busy={!!busy} onClick={() => act("printing.logo", { remove: true })}>Remove logo</Button></>}<input type="file" accept="image/png,image/jpeg" aria-label="Choose a logo" onChange={(e) => { logo(e.target.files?.[0]); e.target.value = ""; }} /></Card>}
        {tab === "stations" && <Card><p className="muted small">Leave this empty to print everything on one ticket. Add a station to send some categories to their own printer; everything else goes to Kitchen.</p>{f.stations.map((s: Row, i: number) => <div key={i} className="card soft"><div className="row end"><div style={{ flex: 1 }}><Text label="Station name" value={s.name} onChange={(v) => station(i, { name: v })} maxLength={24} placeholder="BBQ" /></div><Button icon="trash" aria-label="Remove this station" onClick={() => set("stations")(f.stations.filter((_: Row, j: number) => j !== i))} /></div><Many label="Menu categories" value={s.categories} onChange={(v) => station(i, { categories: v })} options={d.categories.map((c: string) => [c, c])} /></div>)}<Button icon="add" disabled={f.stations.length >= d.max_stations} onClick={() => set("stations")([...f.stations, { name: "", categories: [] }])}>Add a station</Button></Card>}
        {tab === "test" && <Card><Note>Tests use the saved settings: save first.</Note><Button icon="print" busy={!!busy} onClick={() => act("printing.test", { kind: "kitchen" })}>Print a test ticket</Button><Button icon="print" busy={!!busy} onClick={() => act("printing.test", { kind: "bill" })}>Print a test bill</Button><h3>Links for the kitchen screens</h3><p className="small" style={{ display: "block", overflowWrap: "anywhere" }}>All stations: <a href={link}>{link}</a></p>{stations.map((n) => <p key={n} className="small" style={{ display: "block", overflowWrap: "anywhere" }}>{n}: {link}&amp;station={encodeURIComponent(n)}</p>)}</Card>}
        <Card><h2>Preview</h2><p className="muted small">With the saved settings, {d.paper_mm} mm paper</p><pre>{tab === "stations" ? d.ticket_preview : d.bill_preview}</pre></Card>
      </div>
    </Page>
  );
}

// ---------------------------------------------------------------- Payment QR (docs/RAAST.md)
export function PaymentQr() { const screen = useScreen("payments"); return <Loaded of={screen}>{(d) => <PaymentForm key={d.updated_at ?? "new"} d={d} />}</Loaded>; }
function PaymentForm({ d }: { d: Row }) {
  const { act, busy } = useAct(), [f, set] = useForm<Row>({ on: d.on, iban: "", title: d.title ?? "" });
  return (
    <Page sub={d.updated_at ? `For this branch only. Last changed ${when(d.updated_at)} by ${d.updated_by || "?"}` : "For this branch only"} actions={<Button kind="main" busy={busy === "raast.save"} onClick={() => act("raast.save", f)}>Save settings</Button>}>
      <div className="grid two">
        <Card><h2>Bank account for Raast</h2>
          <Toggle label="Show the payment QR" hint="On printed bills, the cashier's screen, the guest's phone at the table and the rider's phone." on={f.on} onChange={set("on")} />
          <Text label={d.account ? "New IBAN (leave empty to keep the saved one)" : "IBAN"} value={f.iban} onChange={set("iban")} placeholder="PK.." autoComplete="off" hint={d.account ? `Saved: ${d.account}` : "24 letters and numbers, from the restaurant's bank app."} />
          <Text label="Account title" value={f.title} onChange={set("title")} maxLength={60} hint="Exactly as the bank shows it. Guests compare it before they pay." /></Card>
        <Card><h2>Try it</h2>{d.test ? <div className="pay-code"><img src={d.test.image} alt="Raast QR code to pay PKR 10" /><b>{pkr(d.test.amount)} to {d.test.title}</b><span className="muted small">{d.test.account}</span></div> : <p className="muted">Save the account first. A test code for PKR 10 appears here.</p>}
          <Note tone="warn">Scan it with a bank app and check the name and the amount before guests use it. The app cannot see when money arrives: staff must check the bank app each time.</Note></Card>
      </div>
    </Page>
  );
}

// ---------------------------------------------------------------- Extra charges (docs/BILLING.md)
export function Charges() { const screen = useScreen("charges"); return <Loaded of={screen}>{(d) => <ChargeForm key={d.updated_at ?? "new"} d={d} />}</Loaded>; }
const IDEAS: Row[] = [{ label: "Birthday set-up", kind: "amount", value: "" }, { label: "Packing", kind: "amount", value: "" }, { label: "Service charge", kind: "percent", value: "" }];
function ChargeForm({ d }: { d: Row }) {
  const { act, busy } = useAct(), [rows, setRows] = useState<Row[]>(d.charges.map((c: Row) => ({ ...c, value: String(c.value) })));
  const change = (i: number, x: Row) => setRows(rows.map((r, j) => (j === i ? { ...r, ...x } : r))), ready = rows.every((r) => r.label.trim().length > 1 && Number(r.value) > 0);
  return (
    <Page sub={d.updated_at ? `For this branch only. Last changed ${when(d.updated_at)} by ${d.updated_by || "?"}` : "For this branch only"} actions={<Button kind="main" busy={busy === "charges.save"} disabled={!ready} onClick={() => act("charges.save", { charges: rows.map((r) => ({ ...r, value: Number(r.value) })) })}>Save the list</Button>}>
      <Note>Nothing is added to a bill by itself. The cashier picks a charge from this list on the bill, before the guest pays.</Note>
      <Card className="narrow">{!rows.length && <><p className="muted">No charges yet. Start with one of these, then type your own amount:</p><div className="buttons">{IDEAS.map((x) => <Button key={x.label} icon="add" onClick={() => setRows([{ ...x }])}>{x.label}</Button>)}</div></>}
        {rows.map((r, i) => <div key={r.id ?? `new${i}`} className="card soft"><div className="row two"><Text label="Name on the bill" value={r.label} maxLength={30} onChange={(label) => change(i, { label })} /><Select label="Kind" value={r.kind} onChange={(kind) => change(i, { kind })} options={[["amount", "Amount in PKR"], ["percent", "Percent of the food"]]} /></div>
          <div className="row end"><Num label={r.kind === "percent" ? `Percent (at most ${d.most_percent})` : "Amount (PKR)"} min={0} value={r.value} onChange={(value) => change(i, { value })} /><Button icon="trash" aria-label={`Remove ${r.label || "this charge"}`} onClick={() => setRows(rows.filter((_, j) => j !== i))}>Remove</Button></div></div>)}
        {rows.length > 0 && rows.length < d.most && <Button icon="add" onClick={() => setRows([...rows, { label: "", kind: "amount", value: "" }])}>Add another charge</Button>}</Card>
    </Page>
  );
}
