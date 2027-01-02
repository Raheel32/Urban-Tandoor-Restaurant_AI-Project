// New order: staff take an order themselves, at the counter, on the phone or at a table (docs/STAFF_ORDERS.md).
// The prices here are only for the eye: the server adds everything up again from the menu.
import { useEffect, useState } from "react";
import type { Row } from "../api";
import { num, pkr, plural } from "../format";
import { Icon } from "../icons";
import { useAct, useMay, useScreen, useShared } from "../state";
import { Button, Card, Check, Dialog, Loaded, Note, Page, Search, Select, Tabs, Text, useForm, useNarrow, useSlow } from "../ui";

type Kind = "takeaway" | "pickup" | "delivery" | "dine_in" | "foodpanda";
interface Line { key: string; id: string; deal?: boolean; name: string; size?: Row; extras: Row[]; choices: Row[]; note: string; qty: number; price: number }
const KINDS: [Kind, string, string][] = [["takeaway", "Takeaway", "pickup"], ["dine_in", "Table", "dine_in"], ["pickup", "Phone pickup", "pickup"], ["delivery", "Delivery", "delivery"], ["foodpanda", "Foodpanda", "pickup"]];
const PAY: Record<string, string> = { cash: "Cash", card: "Card", online: "Online transfer" };
const MOST = 20;
const newKey = () => `${Date.now().toString(36)}${Math.random().toString(36).slice(2, 10)}`;

export function NewOrder({ part }: { part: string }) {
  const screen = useScreen("order-form", {}, 60);
  return <Loaded of={screen}>{(d) => <Form d={d} table={part} />}</Loaded>;
}

function Form({ d, table }: { d: Row; table: string }) {
  const { act, busy } = useAct(), { go } = useShared(), may = useMay(), narrow = useNarrow();
  const kinds = KINDS.filter(([, , type]) => d.types.includes(type));
  const [kind, setKind] = useState<Kind>(table ? "dine_in" : kinds[0]?.[0] ?? "takeaway");
  const [f, set, reset] = useOrder(table, d), [cart, setCart] = useState<Line[]>([]), [key, setKey] = useState(newKey);
  const [category, setCategory] = useState(""), [search, setSearch] = useState(""), [open, setOpen] = useState<Row | null>(null);
  const groups = [...(d.deals.length ? [{ name: "Deals", dishes: d.deals.map((x: Row) => ({ ...x, deal: true, can: true })) }] : []), ...d.categories] as { name: string; dishes: Row[] }[];
  const words = search.trim().toLowerCase(), shown = groups.map((g) => ({ ...g, dishes: g.dishes.filter((x) => (words ? x.name.toLowerCase().includes(words) : !category || g.name === category)) })).filter((g) => g.dishes.length);

  const add = (line: Omit<Line, "key">) => {
    const id = [line.id, line.size?.id, line.extras.map((e) => e.id).sort().join("+"), line.choices.map((c) => c.menu_id).join("+"), line.note].join("|");
    setCart((all) => (all.some((l) => l.key === id) ? all.map((l) => (l.key === id ? { ...l, qty: Math.min(MOST, l.qty + line.qty) } : l)) : [...all, { ...line, key: id }]));
  };
  const tap = (x: Row) => ((x.deal ? x.choices.length : x.sizes.length > 1 || x.extras.length) ? setOpen(x) : add({ id: x.id, deal: x.deal, name: x.name, size: x.sizes?.[0], extras: [], choices: [], note: "", qty: 1, price: x.sizes?.[0]?.price ?? x.price }));
  const count = (l: Line, by: number) => setCart((all) => all.map((x) => (x.key === l.key ? { ...x, qty: Math.min(MOST, x.qty + by) } : x)).filter((x) => x.qty > 0));

  const items = cart.reduce((s, l) => s + l.qty, 0), sum = cart.reduce((s, l) => s + l.qty * l.price, 0), area = d.areas.find((a: Row) => a.name === f.area) as Row | undefined;
  const fee: number | null = kind !== "delivery" ? 0 : area ? (area.free_above != null && sum >= area.free_above ? 0 : area.fee) : d.areas.length ? null : d.delivery_fee;
  const missing = !cart.length ? "Add a dish first." : kind === "dine_in" && !f.table_no ? "Choose the table." : kind === "foodpanda" && f.foodpanda_no.trim().length < 3 ? "Type the order number from the Foodpanda tablet." : ["pickup", "delivery"].includes(kind) && (!f.phone.trim() || !f.name.trim()) ? "Type the guest's phone number and name."
    : kind === "delivery" && (!f.address.trim() || (d.areas.length > 0 && !f.area)) ? "Type the address and choose the area." : "";
  const send = async (pay: boolean) => {
    const label = d.tables.find((t: Row) => String(t.no) === f.table_no)?.label;
    const r = await act("order.new", {
      type: kind, key, pay, name: f.name.trim() || (kind === "dine_in" ? label : ""), phone: ["pickup", "delivery"].includes(kind) ? f.phone : "", foodpanda_no: f.foodpanda_no,
      ...(kind === "delivery" ? { address: f.address, area: f.area, landmark: f.landmark, instructions: f.instructions } : {}),
      ...(kind === "dine_in" ? { table_no: Number(f.table_no) } : {}), ...(kind === "pickup" ? { pickup_time: f.pickup_time } : {}), payment: kind === "delivery" ? f.payment : "", note: f.note,
      items: cart.map((l) => (l.deal ? { deal_id: l.id, quantity: l.qty, choices: l.choices.map((c) => c.menu_id), notes: l.note }
        : { menu_id: l.id, quantity: l.qty, variant_id: l.size?.id, addon_ids: l.extras.map((e) => e.id), notes: l.note })),
    }, pay ? "pay" : "send");
    if (!r) return;                                            // the cart stays, so the mistake can be corrected
    setCart([]); reset(); setKey(newKey());
    if (r.bill_no) go(`bills/${r.bill_no}`);
  };
  const cartId = "the-order", room = d.tables.find((t: Row) => String(t.no) === f.table_no)?.room as string | undefined;
  return (
    <Page actions={may("orders.accept", "kitchen.update", "orders.handover", "orders.create") && <Button icon="back" onClick={() => go("board")}>Order board</Button>}>
      {!d.day_ready && <Note tone="warn">The day has not been started. The order is saved, but the kitchen gets it only after the day is started.</Note>}
      <Tabs label="What kind of order" value={kind} onChange={setKind} options={kinds.map(([k, label]) => [k, label])} />
      <div className="taking">
        <section className="stack" aria-label="Menu">
          <Search value={search} onChange={setSearch} placeholder="Find a dish" />
          {!words && <div className="chips" role="group" aria-label="Category"><button type="button" aria-pressed={!category} onClick={() => setCategory("")}>All</button>{groups.map((g) => <button key={g.name} type="button" aria-pressed={category === g.name} onClick={() => setCategory(g.name)}>{g.name}</button>)}</div>}
          {!shown.length && <p className="card muted">No dish has this name.</p>}
          {shown.map((g) => <div key={g.name} className="stack"><h2>{g.name}</h2><div className="dishes">{g.dishes.map((x) => {
            const n = cart.filter((l) => l.id === x.id).reduce((s, l) => s + l.qty, 0);
            return <button key={x.id} type="button" className="dish" disabled={!x.can} onClick={() => tap(x)}><b>{x.name}</b><span className="row between"><span className="muted">{x.can ? pkr(x.sizes?.[0]?.price ?? x.price) : "Sold out"}</span>{n > 0 && <span className="badge" aria-label={`${n} in the order`}>{n}</span>}</span>{x.low && x.can && <small className="warn-text">Only a few left</small>}</button>;
          })}</div></div>)}
        </section>
        <Card id={cartId} className="cart" aria-label="The order">
          <div className="row between"><h2>The order</h2><span className="muted">{items ? plural(items, "item") : ""}</span></div>
          {!cart.length && <p className="muted">Tap a dish to add it.</p>}
          <div className="list">{cart.map((l) => <div key={l.key} className="list-row"><span className="grow"><b>{l.name}</b>{[l.size && l.size.many && l.size.name, ...l.extras.map((e) => `+ ${e.name}`), ...l.choices.map((c) => c.name), l.note].filter(Boolean).map((t, i) => <small key={i} className="muted">{t as string}</small>)}<small>{pkr(l.qty * l.price)}</small></span>
            <span className="qty-box"><Button icon={l.qty === 1 ? "trash" : "minus"} aria-label={l.qty === 1 ? `Remove ${l.name}` : `One less ${l.name}`} onClick={() => count(l, -1)} /><b aria-live="polite">{l.qty}</b><Button icon="add" aria-label={`One more ${l.name}`} disabled={l.qty >= MOST} onClick={() => count(l, 1)} /></span></div>)}</div>
          <hr />
          {kind === "takeaway" && <Text label="Name to call out (optional)" value={f.name} onChange={set("name")} />}
          {kind === "foodpanda" && <><Text label="Foodpanda order number" value={f.foodpanda_no} onChange={set("foodpanda_no")} maxLength={24} hint="From the Foodpanda tablet. Foodpanda's rider asks for this number." /><Note>Accept the order on the Foodpanda tablet too. Foodpanda pays you later, so no money goes in the drawer.</Note></>}
          {kind === "dine_in" && <Select label="Table" value={f.table_no} onChange={set("table_no")} options={[["", "Choose the table"], ...d.tables.map((t: Row) => [String(t.no), `${t.label}${t.seated ? " (guests are here)" : ""}`] as [string, string])]} />}
          {kind === "dine_in" && room && <Note>{room} The bill adds it by itself. Tell the guest.</Note>}
          {(kind === "pickup" || kind === "delivery") && <Guest f={f} set={set} delivery={kind === "delivery"} areas={d.areas} />}
          {kind === "pickup" && <Text label="Ready at (optional)" type="time" value={f.pickup_time} onChange={set("pickup_time")} hint="Empty means as soon as possible." />}
          {kind === "delivery" && <Select label="The guest pays the rider with" value={f.payment} onChange={set("payment")} options={(d.payments as string[]).map((p) => [p, PAY[p] ?? p] as [string, string])} />}
          <Text label="Note for the kitchen (optional)" value={f.note} onChange={set("note")} maxLength={300} />
          {kind === "delivery" && <div className="total"><span className="muted">Delivery</span><span>{fee === null ? "Choose the area" : fee === undefined ? "Not set up" : fee ? pkr(fee) : "Free"}</span></div>}
          {area?.min != null && sum < area.min && cart.length > 0 && <Note tone="warn">{area.name} needs an order of {pkr(area.min)} or more.</Note>}
          <div className="cart-end">
          <div className="total big"><b>Total</b><strong>{pkr(sum + (fee ?? 0))}</strong></div>
          {missing && cart.length > 0 && <p className="muted small" role="status">{missing}</p>}
          <Button kind={kind === "takeaway" && may("payments.take") ? "plain" : "main"} wide className="big" icon="pot" busy={busy === "send"} disabled={!!missing || !!busy} onClick={() => send(false)}>Send to kitchen</Button>
          {may("payments.take") && !["delivery", "foodpanda"].includes(kind) && <Button kind={kind === "takeaway" ? "main" : "plain"} wide className="big" icon="cash" busy={busy === "pay"} disabled={!!missing || !!busy} onClick={() => send(true)}>Send and take payment</Button>}
          </div>
        </Card>
      </div>
      {narrow && items > 0 && <button type="button" className="to-cart" onClick={() => document.getElementById(cartId)?.scrollIntoView({ behavior: "smooth", block: "start" })}><span>{plural(items, "item")}</span><b>{pkr(sum)}</b><span>See the order <Icon name="down" size={18} /></span></button>}
      {open && <Options x={open} onClose={() => setOpen(null)} onAdd={(l) => { add(l); setOpen(null); }} />}
    </Page>
  );
}

function useOrder(table: string, d: Row) {
  const start = { name: "", phone: "", address: "", area: "", landmark: "", instructions: "", table_no: table, foodpanda_no: "", pickup_time: "", payment: String(d.payments[0] ?? "cash"), note: "" };
  const [f, set] = useForm<Row>(start);
  return [f, set, () => Object.entries({ ...start, table_no: "" }).forEach(([k, v]) => set(k)(v))] as const;
}

/** Phone first: a guest who ordered before does not have to spell the name and address again. */
function Guest({ f, set, delivery, areas }: { f: Row; set: (k: string) => (v: any) => void; delivery: boolean; areas: Row[] }) {
  const phone = useSlow(String(f.phone).replace(/[\s-]/g, ""), 500), known = useScreen("order-customer", { phone: phone.length >= 10 ? phone : "" }), k = known.data;
  useEffect(() => {
    if (!k?.found) return;
    if (!f.name) set("name")(k.name ?? "");
    if (delivery && !f.address) { for (const x of ["address", "landmark", "instructions"]) set(x)(k[x] ?? ""); if (areas.some((a) => a.name === k.area)) set("area")(k.area); }
  }, [k?.phone, k?.found, delivery]);                             // eslint-disable-line
  return (
    <>
      <Text label="Phone number" type="tel" value={f.phone} onChange={set("phone")} placeholder="0300 1234567" hint={k?.found ? `Ordered ${plural(k.orders, "time")} before. Check that the details are still right.` : undefined} />
      <Text label="Guest's name" value={f.name} onChange={set("name")} />
      {delivery && <>
        {areas.length > 0 && <Select label="Area" value={f.area} onChange={set("area")} options={[["", "Choose the area"], ...areas.map((a) => [a.name, `${a.name}, ${a.fee ? pkr(a.fee) : "free"}`] as [string, string])]} />}
        <Text label="Full address" value={f.address} onChange={set("address")} placeholder="House, street, block" />
        <Text label="Landmark (optional)" value={f.landmark} onChange={set("landmark")} />
        <Text label="For the rider (optional)" value={f.instructions} onChange={set("instructions")} /></>}
    </>
  );
}

function Options({ x, onClose, onAdd }: { x: Row; onClose: () => void; onAdd: (l: Omit<Line, "key">) => void }) {
  const sizes = (x.sizes ?? []) as Row[], [size, setSize] = useState<string>(sizes[0]?.id ?? ""), [extras, setExtras] = useState<string[]>([]), [note, setNote] = useState(""), [qty, setQty] = useState(1);
  const [picks, setPicks] = useState<string[]>(() => (x.choices ?? []).map((c: Row) => c.options[0]?.menu_id ?? ""));
  const s = sizes.find((v) => v.id === size), more = ((x.extras ?? []) as Row[]).filter((e) => extras.includes(e.id)), price = (s?.price ?? x.price) + more.reduce((t, e) => t + e.price, 0);
  const choices = ((x.choices ?? []) as Row[]).map((c, i) => c.options.find((o: Row) => o.menu_id === picks[i])).filter(Boolean) as Row[];
  return (
    <Dialog title={x.name} onClose={onClose}>
      {x.deal && <p className="muted">{x.includes.join(", ")}</p>}
      {sizes.length > 1 && <Select label="Size" value={size} onChange={setSize} options={sizes.map((v) => [v.id, `${v.name}, ${pkr(v.price)}`] as [string, string])} />}
      {(x.choices ?? []).map((c: Row, i: number) => <Select key={i} label={c.qty > 1 ? `${c.label} (${c.qty})` : c.label} value={picks[i]} onChange={(v) => setPicks(picks.map((p, j) => (j === i ? v : p)))} options={c.options.map((o: Row) => [o.menu_id, o.name] as [string, string])} />)}
      {(x.extras ?? []).length > 0 && <fieldset className="plain"><legend><b>Extras</b></legend>{x.extras.map((e: Row) => <Check key={e.id} label={`${e.name}, ${e.price ? `+${num(e.price)}` : "free"}`} on={extras.includes(e.id)} onChange={(on) => setExtras(on ? [...extras, e.id] : extras.filter((v) => v !== e.id))} />)}</fieldset>}
      <Text label="Note (optional)" value={note} onChange={setNote} placeholder="Less spicy" maxLength={200} />
      <div className="row between"><span className="qty-box"><Button icon="minus" aria-label="One less" disabled={qty <= 1} onClick={() => setQty(qty - 1)} /><b aria-live="polite">{qty}</b><Button icon="add" aria-label="One more" disabled={qty >= MOST} onClick={() => setQty(qty + 1)} /></span>
        <Button kind="main" disabled={choices.length < (x.choices ?? []).length} onClick={() => onAdd({ id: x.id, deal: x.deal, name: x.name, size: s && { ...s, many: sizes.length > 1 }, extras: more, choices, note: note.trim(), qty, price })}>Add for {pkr(price * qty)}</Button></div>
    </Dialog>
  );
}
