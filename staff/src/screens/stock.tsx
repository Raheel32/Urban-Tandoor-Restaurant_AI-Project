// Stock: levels, wastage and corrections; purchase orders and deliveries; the blind stock count.
import { useEffect, useState } from "react";
import type { Row } from "../api";
import { day, num, pkr, plural, when } from "../format";
import { useAct, useMay, useScreen, useShared } from "../state";
import { Approval, Button, Card, Dialog, Loaded, More, Note, Num, Page, Pill, Search, Select, Stat, Table, Tabs, Text, useForm, type Tone } from "../ui";

const LEVEL: Record<string, [string, Tone]> = { OK: ["In stock", "ok"], REORDER: ["Low", "warn"], OUT: ["Out", "bad"] };
const level = (s: string) => LEVEL[s] ?? (/out/i.test(s) ? LEVEL.OUT : /ok/i.test(s) ? LEVEL.OK : LEVEL.REORDER);

export function Stock() {
  const screen = useScreen("stock", {}, 30), may = useMay(), [search, setSearch] = useState(""), [cat, setCat] = useState(""), [only, setOnly] = useState<"" | "Low" | "Out">("");
  const [work, setWork] = useState<{ kind: "waste" | "adjust" | "history"; id: string } | null>(null);
  return (
    <Loaded of={screen}>{(d) => {
      const words = search.trim().toLowerCase(), t = d.totals;
      const rows = d.rows.filter((r: Row) => (!cat || r.category === cat) && (!only || level(r.status)[0] === only) && (!words || r.name.toLowerCase().includes(words)));
      return (
        <Page title="Stock" sub="Ingredients, reorder points, wastage and corrections" actions={may("inventory.waste") && <Button kind="main" icon="trash" onClick={() => setWork({ kind: "waste", id: "" })}>Record wastage</Button>}>
          <div className="grid four stats"><Stat label="Ingredients" value={num(t.items)} onClick={only ? () => setOnly("") : undefined} /><Stat label="Stock value" value={pkr(Math.round(t.value))} /><Stat label="Low" tone="warn" icon="warn" value={t.reorder} onClick={() => setOnly(only === "Low" ? "" : "Low")} /><Stat label="Out" tone="bad" icon="late" value={t.out} onClick={() => setOnly(only === "Out" ? "" : "Out")} /></div>
          {d.dishes.length > 0 && <Card><details><summary>{plural(d.dishes.length, "dish", "dishes")} affected by low stock</summary><div className="list">{d.dishes.map((x: Row) => <div key={x.dish} className="list-row"><span><b>{x.dish}</b><br /><small className="muted">Because of {x.because_of}</small></span><Pill tone={x.portions_left > 0 ? "warn" : "bad"}>{plural(x.portions_left, "portion")} left</Pill></div>)}</div></details></Card>}
          <div className="row"><Search value={search} onChange={setSearch} placeholder="Search ingredients" /><select aria-label="Category" style={{ width: "auto", maxWidth: "100%" }} value={cat} onChange={(e) => setCat(e.target.value)}><option value="">All categories</option>{d.categories.map((c: string) => <option key={c}>{c}</option>)}</select>{only && <Button icon="close" onClick={() => setOnly("")}>{only} only</Button>}</div>
          <Table rows={rows.map((r: Row) => ({ ...r, id: r.ingredient_id }))} empty="No ingredient matches." columns={[{ key: "name", label: "Ingredient" }, { key: "category", label: "Category" },
            { key: "available", label: "Free to use", show: (r) => { const [, tone] = level(r.status), full = Math.max(r.target_stock || 0, r.reorder_level * 2 || 0, r.available, 1); return <div><span className="total"><b>{num(r.available)} {r.unit}</b><small className="muted">Reorder at {num(r.reorder_level)}</small></span><div className={`meter ${tone}`}><i style={{ width: `${Math.max(0, Math.min(100, (r.available / full) * 100))}%` }} /></div>{r.reserved > 0 && <small className="muted">{num(r.reserved)} held for orders</small>}</div>; } },
            { key: "supplier", label: "Supplier" }, { key: "value", label: "Value", right: true, show: (r) => pkr(r.value) }, { key: "status", label: "Status", show: (r) => <Pill tone={level(r.status)[1]}>{level(r.status)[0]}</Pill> },
            { key: "do", label: "", right: true, show: (r) => <More label={`More for ${r.name}`} items={[may("inventory.waste") && ["Record wastage", () => setWork({ kind: "waste", id: r.ingredient_id })], may("inventory.waste") && ["Correct the stock", () => setWork({ kind: "adjust", id: r.ingredient_id })], ["Show the history", () => setWork({ kind: "history", id: r.ingredient_id })]]} /> }]} />
          {work && (work.kind === "history" ? <History r={d.rows.find((x: Row) => x.ingredient_id === work.id)} onClose={() => setWork(null)} /> : <Change d={d} kind={work.kind} id={work.id} onClose={() => setWork(null)} />)}
        </Page>
      );
    }}</Loaded>
  );
}
function Change({ d, kind, id, onClose }: { d: Row; kind: "waste" | "adjust"; id: string; onClose: () => void }) {
  const { act, busy } = useAct(), waste = kind === "waste", reasons: string[] = waste ? d.waste_reasons : d.adjust_reasons;
  const [f, set] = useForm<Row>({ ingredient_id: id, quantity: "", way: "add", reason: reasons[0], detail: "", manager: "", manager_pin: "" });
  const r = d.rows.find((x: Row) => x.ingredient_id === f.ingredient_id), n = Number(f.quantity) || 0, big = r && n * r.unit_cost > d.approval_above;
  const save = async () => {
    const body = { ingredient_id: f.ingredient_id, reason: f.reason, detail: f.detail, ...(big ? { manager: f.manager, manager_pin: f.manager_pin } : {}) };
    if (await (waste ? act("stock.waste", { ...body, quantity: n }) : act("stock.adjust", { ...body, change: f.way === "add" ? n : -n }))) onClose();
    set("manager_pin")("");
  };
  return (
    <Dialog title={waste ? "Record wastage" : "Correct the stock"} onClose={onClose}>
      <Select label="Ingredient" value={f.ingredient_id} onChange={set("ingredient_id")} options={[["", "Choose…"], ...[...d.rows].sort((a: Row, b: Row) => a.name.localeCompare(b.name)).map((x: Row) => [x.ingredient_id, `${x.name} (${num(x.available)} ${x.unit ?? ""} free)`] as [string, string])]} />
      {!waste && <Tabs label="Direction" value={f.way} onChange={set("way")} options={[["add", "Add"], ["remove", "Remove"]]} />}
      <Num label={`Quantity${r?.unit ? ` (${r.unit})` : ""}`} value={f.quantity} onChange={set("quantity")} hint={r && n > 0 ? `About ${pkr(n * r.unit_cost)}` : undefined} />
      <Select label="Reason" value={f.reason} onChange={set("reason")} options={reasons} /><Text label="What happened (needed for “Other”)" value={f.detail} onChange={set("detail")} />
      {big && <><p className="muted small">More than {pkr(d.approval_above)}:</p><Approval permission="inventory.approve" f={f} set={set} /></>}
      <Button kind="main" busy={!!busy} disabled={!f.ingredient_id || !n} onClick={save}>{waste ? "Record wastage" : "Save correction"}</Button>
    </Dialog>
  );
}
function History({ r, onClose }: { r: Row; onClose: () => void }) {
  const screen = useScreen("stock", { ingredient: r.ingredient_id });
  return <Dialog title={r.name} onClose={onClose} wide><Loaded of={screen}>{(d) => <Table rows={d.moves ?? []} empty="Nothing has moved yet." columns={[{ key: "type", label: "What" }, { key: "date", label: "Date", show: (m) => day(m.date) }, { key: "change", label: "Change", right: true, show: (m) => `${m.change > 0 ? "+" : ""}${num(m.change)} ${m.unit ?? ""}` }, { key: "ref", label: "Number" }, { key: "reason", label: "Reason" }, { key: "by", label: "By" }]} />}</Loaded></Dialog>;
}

// ---------------------------------------------------------------- Purchasing
export function Purchasing() {
  const screen = useScreen("purchasing", {}, 30), may = useMay(), { act, busy } = useAct(), manage = may("purchasing.manage");
  const [tab, setTab] = useState<"order" | "open" | "deliveries">(manage ? "order" : "open"), [free, setFree] = useState(false);
  return (
    <Loaded of={screen}>{(d) => { const lines = d.suggestions.reduce((s: number, g: Row) => s + g.lines.length, 0); return (
      <Page title="Purchasing" sub="Order low ingredients, follow purchase orders, book deliveries" actions={may("inventory.receive") && <Button icon="truck" onClick={() => setFree(true)}>Delivery without an order</Button>}>
        <Tabs label="Purchasing" value={tab} onChange={setTab} options={[...(manage ? [["order", "To order", lines] as [typeof tab, string, number]] : []), ["open", "Open purchase orders", d.orders.length], ["deliveries", "Recent deliveries", d.deliveries.length]]} />
        {tab === "order" && (lines ? <><Note>This makes one draft per supplier. Nothing is sent: you check and approve each draft first.</Note><Button kind="main" icon="add" className="narrow" busy={!!busy} onClick={async () => { if (await act("po.auto")) setTab("open"); }}>Make draft purchase orders</Button>
          {d.suggestions.map((g: Row) => <Card key={g.supplier}><div className="total"><h3>{g.supplier}</h3><b>About {pkr(g.total)}</b></div><div className="list">{g.lines.map((l: Row) => <div key={l.ingredient_id} className="list-row"><span><b>{l.name}</b> <Pill tone={level(l.status)[1]}>{level(l.status)[0]}</Pill><br /><small className="muted">Free {num(l.available)}, target {num(l.target_stock)}{l.on_order ? `, already ordered ${num(l.on_order)}` : ""}</small></span><span className="right"><b>{num(l.qty)} {l.unit}</b><br /><small className="muted">{pkr(l.value)}</small></span></div>)}</div></Card>)}</> : <p className="card muted">Nothing is below its reorder level, or it is already on order.</p>)}
        {tab === "open" && (d.orders.length ? d.orders.map((p: Row) => <Order key={`${p.po_no}${p.status}${p.total}`} p={p} />) : <p className="card muted">No open purchase orders.</p>)}
        {tab === "deliveries" && <Table rows={d.deliveries} empty="No deliveries yet." columns={[{ key: "no", label: "Delivery" }, { key: "date", label: "Date", show: (x) => day(x.date) }, { key: "supplier", label: "Supplier" }, { key: "po_no", label: "Purchase order" }, { key: "items", label: "Items", right: true }, { key: "value", label: "Value", right: true, show: (x) => pkr(x.value) }, { key: "by", label: "Received by" }]} />}
        {free && <FreeDelivery d={d} onClose={() => setFree(false)} />}
      </Page>); }}</Loaded>
  );
}
function Order({ p }: { p: Row }) {
  const { act, busy } = useAct(), may = useMay(), { say } = useShared(), draft = p.status === "DRAFT", manage = may("purchasing.manage"), waiting: Row[] = p.outstanding ?? [];
  const cost = Object.fromEntries(p.lines.map((l: Row) => [l.ingredient_id, l.unit_cost])), base: Row[] = draft ? p.lines : waiting;
  const [rows, setRows] = useState<Row[]>(base.map((l) => ({ ingredient_id: l.ingredient_id, name: l.name, unit: l.unit, qty: String(l.qty), unit_cost: String(l.unit_cost ?? cost[l.ingredient_id]) })));
  const [note, setNote] = useState(""), [close, setClose] = useState(false), [f, set] = useForm<Row>({ manager: "", manager_pin: "" }), [why, setWhy] = useState("");
  const edit = (i: number, k: string) => (v: string) => setRows(rows.map((r, j) => (j === i ? { ...r, [k]: v } : r)));
  const body = () => rows.map((r) => ({ ingredient_id: r.ingredient_id, qty: Number(r.qty) || 0, unit_cost: Number(r.unit_cost) || 0 }));
  const changed = draft && rows.some((r, i) => Number(r.qty) !== Number(p.lines[i]?.qty) || Number(r.unit_cost) !== Number(p.lines[i]?.unit_cost));
  const fields = rows.map((r, i) => <div key={r.ingredient_id} className="row end"><b style={{ flex: "1 1 150px" }}>{r.name}{r.unit && <span className="muted"> ({r.unit})</span>}</b><div style={{ flex: "0 1 120px" }}><Num label={draft ? "Quantity" : "Arrived"} value={r.qty} onChange={edit(i, "qty")} /></div><div style={{ flex: "0 1 130px" }}><Num label="PKR each" value={r.unit_cost} onChange={edit(i, "unit_cost")} /></div></div>);
  return (
    <Card><div className="row between"><div><h3>{p.supplier_name}</h3><p className="muted small">{p.po_no}</p></div><div className="row"><Pill tone={draft ? "warn" : "info"}>{p.status_text}</Pill><b>{pkr(p.total)}</b>{manage && <More label={`More for ${p.po_no}`} items={[[p.status === "PARTIAL" || /PART/.test(p.status) ? "Close: the rest is not coming" : "Cancel this order", () => setClose(true)]]} />}</div></div>
      {draft && manage ? <>{fields}<p className="muted small">Set a quantity to 0 to take a line out.</p>{changed ? <Button busy={!!busy} onClick={() => act("po.save", { po_no: p.po_no, lines: body() })}>Save changes</Button> : <><Approval permission="purchasing.approve" f={f} set={set} /><Button kind="main" icon="check" busy={!!busy} onClick={() => act("po.step", { po_no: p.po_no, step: "approve", ...f })}>Approve</Button></>}</>
        : <div className="list">{p.lines.map((l: Row) => <div key={l.ingredient_id} className="list-row"><span>{l.name}</span><span>{num(l.received_qty)} of {num(l.qty)} {l.unit} arrived</span></div>)}</div>}
      {p.text && <details><summary>Text for the supplier</summary><div className="stack"><pre>{p.text}</pre><Button onClick={() => navigator.clipboard?.writeText(p.text).then(() => say("Copied. Paste it into WhatsApp or an email.", "ok"))}>Copy</Button></div></details>}
      {p.status === "APPROVED" && manage && <Button icon="send" busy={!!busy} onClick={() => act("po.step", { po_no: p.po_no, step: "send" })}>Mark as sent to the supplier</Button>}
      {!draft && waiting.length > 0 && may("inventory.receive") && <details><summary>Receive what arrived</summary><div className="stack">{fields}<Text label="Note (invoice number, damaged items…)" value={note} onChange={setNote} /><Button kind="main" icon="truck" busy={!!busy} onClick={() => act("po.receive", { po_no: p.po_no, lines: body(), note })}>Book delivery</Button></div></details>}
      {close && <Dialog title={`Close ${p.po_no}`} onClose={() => setClose(false)}><Text label="Reason" value={why} onChange={setWhy} placeholder="e.g. supplier is out of stock" /><Button kind="danger" busy={!!busy} disabled={!why.trim()} onClick={async () => { if (await act("po.step", { po_no: p.po_no, step: "close", reason: why })) setClose(false); }}>Close this order</Button></Dialog>}
    </Card>
  );
}
function FreeDelivery({ d, onClose }: { d: Row; onClose: () => void }) {
  const { act, busy } = useAct(), [supplier, setSupplier] = useState(""), [note, setNote] = useState(""), [rows, setRows] = useState<Row[]>([]);
  const add = (id: string) => { const x = d.ingredients.find((i: Row) => i.id === id); if (x && !rows.some((r) => r.ingredient_id === id)) setRows([...rows, { ingredient_id: id, name: x.name, unit: x.unit, qty: "", unit_cost: String(x.unit_cost) }]); };
  const edit = (i: number, k: string) => (v: string) => setRows(rows.map((r, j) => (j === i ? { ...r, [k]: v } : r)));
  return (
    <Dialog title="Delivery without an order" onClose={onClose} wide>
      <Select label="Supplier" value={supplier} onChange={setSupplier} options={[["", "Not known"], ...d.suppliers.map((s: Row) => [s.id, s.name] as [string, string])]} />
      {rows.map((r, i) => <div key={r.ingredient_id} className="row end"><b style={{ flex: "1 1 150px" }}>{r.name} {r.unit && <span className="muted">({r.unit})</span>}</b><div style={{ flex: "0 1 120px" }}><Num label="Quantity" value={r.qty} onChange={edit(i, "qty")} /></div><div style={{ flex: "0 1 130px" }}><Num label="PKR each" value={r.unit_cost} onChange={edit(i, "unit_cost")} /></div><Button icon="close" aria-label={`Take ${r.name} out`} onClick={() => setRows(rows.filter((_, j) => j !== i))} /></div>)}
      <Select label="Add what arrived" value="" onChange={add} options={[["", "Choose an ingredient…"], ...d.ingredients.map((i: Row) => [i.id, `${i.name} (${i.unit ?? ""})`] as [string, string])]} />
      <Text label="Note (invoice number…)" value={note} onChange={setNote} />
      <Button kind="main" busy={!!busy} disabled={!rows.some((r) => Number(r.qty) > 0)} onClick={async () => { if (await act("delivery.book", { supplier_id: supplier, note, lines: rows.map((r) => ({ ingredient_id: r.ingredient_id, qty: Number(r.qty) || 0, unit_cost: Number(r.unit_cost) || 0 })) })) onClose(); }}>Book delivery</Button>
    </Dialog>
  );
}

// ---------------------------------------------------------------- Stock count
export function StockCount() {
  const screen = useScreen("stock-count"), { act, busy } = useAct(), may = useMay(), [cat, setCat] = useState(""), [tab, setTab] = useState<"count" | "review">("count"), [shelf, setShelf] = useState(""), [typed, setTyped] = useState<Record<string, string>>({}), [f, set] = useForm<Row>({ manager: "", manager_pin: "" });
  const c = screen.data?.count, no = c?.no;
  useEffect(() => setTyped({}), [no]);
  return (
    <Loaded of={screen}>{(d) => {
      const past = d.past.length > 0 && <><h2>Past counts</h2><Table rows={d.past} columns={[{ key: "no", label: "Count" }, { key: "date", label: "Date", show: (p) => day(p.date) }, { key: "category", label: "What", show: (p) => p.category || "Everything" }, { key: "status", label: "Status", show: (p) => <Pill tone={p.status === "FINISHED" ? "ok" : "plain"}>{p.status === "FINISHED" ? "Approved" : "Cancelled"}</Pill> }, { key: "approved_by", label: "Approved by" }, { key: "net_value", label: "Difference", right: true, show: (p) => (p.net_value === null || p.net_value === undefined ? "–" : pkr(p.net_value)) }]} /></>;
      if (!c) return <Page title="Stock count" sub="Count what is really on the shelves. You don't see what the system expects."><Card className="narrow"><Select label="What to count" value={cat} onChange={setCat} options={[["", "Everything"], ...d.categories.map((x: string) => [x, x] as [string, string])]} /><Button kind="main" busy={!!busy} onClick={() => act("count.start", { category: cat })}>Start the count</Button></Card>{past}</Page>;
      const cats = [...new Set<string>(c.lines.map((l: Row) => l.category))].sort(), here = cats.includes(shelf) ? shelf : cats.length === 1 ? cats[0] : "", waiting = Object.entries(typed).filter(([, v]) => v !== "");
      const save = async () => { if (await act("count.save", { count_no: c.no, counts: Object.fromEntries(waiting.map(([k, v]) => [k, Number(v)])) })) setTyped({}); };
      return (
        <Page title="Stock count" sub={`${c.no} · ${c.category || "everything"} · started by ${c.by}, ${when(c.at)}`} actions={<Pill>{c.done} of {c.lines.length} counted</Pill>}>
          <div className="meter red"><i style={{ width: `${(c.done / Math.max(1, c.lines.length)) * 100}%` }} /></div>
          {d.review && <Tabs label="Part" value={tab} onChange={setTab} options={[["count", "Count"], ["review", "Manager review"]]} />}
          {tab === "count" || !d.review ? <>
            <Tabs label="Shelf" value={here} onChange={setShelf} options={[...(cats.length > 1 ? [""] : []), ...cats].map((x) => { const on = c.lines.filter((l: Row) => !x || l.category === x); return [x, `${x || "All"} ${on.filter((l: Row) => l.counted !== null && l.counted !== undefined).length}/${on.length}`] as [string, string]; })} />
            {c.category && <Note>This count is only for {c.category}. To count everything, a manager cancels it under Manager review and starts a new one.</Note>}
            {(here ? [here] : cats).map((x) => <section key={x} className="stack">{!here && <h2>{x}</h2>}<div className="grid three cards">{c.lines.filter((l: Row) => l.category === x).map((l: Row) => { const v = typed[l.id] ?? (l.counted ?? "").toString(), put = (x: string) => setTyped({ ...typed, [l.id]: x }); return (
              <Card key={l.id}><div className="row between"><div><h3>{l.name}</h3><small className="muted">Unit: {l.unit}</small></div>{typed[l.id] !== undefined ? <Pill tone="warn">Not saved</Pill> : l.counted !== null && l.counted !== undefined && <Pill tone="ok" icon="circle">Saved</Pill>}</div>
                <div className="stepper"><Button icon="minus" aria-label={`One less ${l.name}`} onClick={() => put(String(Math.max(0, Math.round(((Number(v) || 0) - 1) * 100) / 100)))} /><input type="number" inputMode="decimal" min={0} step="any" aria-label={`${l.name} counted`} placeholder="Count" value={v} onChange={(e) => put(e.target.value)} /><Button icon="add" aria-label={`One more ${l.name}`} onClick={() => put(String(Math.round(((Number(v) || 0) + 1) * 100) / 100))} /></div></Card>); })}</div></section>)}
            <div className="save-bar"><Button kind="main" busy={busy === "count.save"} disabled={!waiting.length} onClick={save}>{waiting.length ? `Save ${plural(waiting.length, "count")}` : "Save counts"}</Button></div>
            {!d.review && <p className="muted">When everything is counted, ask a manager to approve it on this screen.</p>}
          </> : <Card>
            <div className="grid three stats"><Stat label="Counted" value={d.review.counted} /><Stat label="Differences" value={d.review.differences} /><Stat label="Net value" value={pkr(d.review.net_value)} /></div>
            <Table rows={d.review.rows} empty="Nothing counted yet, or everything matches." columns={[{ key: "name", label: "Ingredient" }, { key: "expected", label: "Expected", right: true, show: (r) => `${num(r.expected)} ${r.unit ?? ""}` }, { key: "counted", label: "Counted", right: true, show: (r) => `${num(r.counted)} ${r.unit ?? ""}` }, { key: "difference", label: "Difference", right: true, show: (r) => <span className={r.difference < 0 ? "bad-text" : ""}>{num(r.difference)}</span> }, { key: "value", label: "Value", right: true, show: (r) => pkr(r.value) }]} />
            <p className="muted small">Approving sets every counted item to the counted amount. Items nobody counted stay as they are.</p><Approval permission="inventory.approve" f={f} set={set} />
            <div className="buttons">{may("inventory.approve") && <Button busy={busy === "count.cancel"} onClick={() => act("count.cancel", { count_no: c.no })}>Cancel the count</Button>}<Button kind="main" icon="check" busy={busy === "count.finish"} disabled={!d.review.counted} onClick={() => act("count.finish", { count_no: c.no, ...f })}>Approve and update stock</Button></div></Card>}
          {past}
        </Page>
      );
    }}</Loaded>
  );
}
