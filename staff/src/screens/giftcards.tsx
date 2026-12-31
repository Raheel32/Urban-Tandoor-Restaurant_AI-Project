// Gift cards (app/giftcards.py). The code is shown once: afterwards only its last four letters are known.
import { useState } from "react";
import type { Row } from "../api";
import { printPage } from "../device";
import { day, pkr, plural, when } from "../format";
import { useAct, useScreen, useShared } from "../state";
import { Approval, Button, Card, Dialog, Loaded, More, Note, Num, Page, Pill, Search, Stat, Table, Tabs, Text, useForm, useSlow } from "../ui";
import { esc } from "./books";

export function GiftCards() {
  const [q, setQ] = useState(""), screen = useScreen("gift-cards", { search: useSlow(q, 300) }), { branch } = useShared();
  const [open, setOpen] = useState<[string, Row] | null>(null), [ready, setReady] = useState<Row | null>(null), kind = open?.[0], c = open?.[1], close = () => setOpen(null);
  return (
    <Loaded of={screen}>{(d) => (
      <Page sub="A guest pays now, a friend eats later. A sold card is not a sale yet: it counts as one when it is used." actions={<><Button onClick={() => setOpen(["check", {}])}>Check a card</Button><Button kind="main" icon="add" onClick={() => setOpen(["sell", {}])}>Sell a gift card</Button></>}>
        <div className="grid two"><Stat label="Sold this month" value={pkr(d.sold)} /><Stat label="Still on cards" value={pkr(d.left)} note={`${plural(d.cards, "card")}. You owe this as food.`} /></div>
        <Search value={q} onChange={setQ} placeholder="Name, number or last 4 letters" />
        <Table rows={d.rows} empty={q ? "Nothing found." : "No gift cards sold yet."} columns={[{ key: "card_no", label: "Card", show: (x) => <><b>{x.card_no}</b><br /><small className="muted">ends with {x.last4}</small></> },
          { key: "for_name", label: "Names", show: (x) => <>{x.for_name ? `For ${x.for_name}` : "–"}{x.buyer && <><br /><small className="muted">from {x.buyer}</small></>}</> }, { key: "created_at", label: "Sold", show: (x) => <>{day(x.created_at)}<br /><small className="muted">{d.paid_with[x.method]}, {x.by}</small></> },
          { key: "balance", label: "Left", right: true, show: (x) => (x.status === "CANCELLED" ? <Pill tone="bad">Cancelled</Pill> : x.balance ? <>{pkr(x.balance)}{x.balance < x.value && <><br /><small className="muted">of {pkr(x.value)}</small></>}</> : <Pill>Empty</Pill>) },
          { key: "do", label: "", right: true, show: (x) => <More label={`More for ${x.card_no}`} items={[["History", () => setOpen(["history", x])], x.status === "ACTIVE" && x.balance > 0 && ["Code lost: make a new code", () => setOpen(["code", x])], x.status === "ACTIVE" && !x.moves.length && x.branch_id === branch.id && ["Cancel this card", () => setOpen(["cancel", x])]]} /> }]} />
        {kind === "sell" && <Sell d={d} onClose={close} onReady={(r) => { close(); setReady(r); }} />}
        {kind === "check" && <CheckCard onClose={close} />}
        {kind === "history" && c && <Dialog title={c.card_no} onClose={close}><p>{pkr(c.value)}, sold {when(c.created_at)}{c.reference && `, ${c.reference}`}.</p>{c.cancelled && <Note tone="warn">Cancelled: {c.cancelled.reason}</Note>}
          <Table rows={c.moves} empty="Not used yet." columns={[{ key: "at", label: "When", show: (m) => when(m.at) }, { key: "bill_no", label: "Bill" }, { key: "amount", label: "Amount", right: true, show: (m) => `${m.amount < 0 ? "− " : "+ "}${pkr(Math.abs(m.amount))}` }]} /></Dialog>}
        {(kind === "code" || kind === "cancel") && c && <Careful c={c} what={kind} onClose={close} onReady={(r) => { close(); if (r.card) setReady(r); }} />}
        {ready && <Ready r={ready} onClose={() => setReady(null)} />}
      </Page>)}</Loaded>
  );
}

function Sell({ d, onClose, onReady }: { d: Row; onClose: () => void; onReady: (r: Row) => void }) {
  const { act, busy } = useAct(), [key] = useState(() => Math.random().toString(36).slice(2)), [f, set] = useForm<Row>({ value: "", method: "cash", reference: "", buyer: "", for_name: "", message: "" });
  return (
    <Dialog title="Sell a gift card" onClose={onClose}>
      {!d.day_open && <Note tone="warn">Start the day first.</Note>}
      <Num label="Amount in PKR" step={1} min={d.min} max={d.max} value={f.value} onChange={set("value")} hint={`${pkr(d.min)} to ${pkr(d.max)}`} />
      <div className="buttons quick" role="group" aria-label="Amount">{[1000, 2000, 5000].map((v) => <Button key={v} aria-pressed={Number(f.value) === v} onClick={() => set("value")(String(v))}>{pkr(v)}</Button>)}</div>
      <Text label="For (optional)" value={f.for_name} onChange={set("for_name")} maxLength={60} /><Text label="From (optional)" value={f.buyer} onChange={set("buyer")} maxLength={60} />
      <Text label="Message on the card (optional)" value={f.message} onChange={set("message")} maxLength={140} placeholder="Happy birthday!" />
      <Tabs label="How did the guest pay?" value={f.method} onChange={set("method")} options={Object.entries(d.paid_with) as [string, string][]} />
      {f.method !== "cash" && <Text label="Transfer or slip number (optional)" value={f.reference} onChange={set("reference")} maxLength={80} />}
      <Button kind="main" busy={!!busy} disabled={!d.day_open || Number(f.value) < d.min || Number(f.value) > d.max} onClick={async () => { const r = await act("gift.sell", { ...f, key }); if (r) onReady(r); }}>{Number(f.value) > 0 ? `Take ${pkr(Number(f.value))} and make the card` : "Make the card"}</Button>
    </Dialog>
  );
}

function CheckCard({ onClose }: { onClose: () => void }) {
  const { act, busy } = useAct(), [code, setCode] = useState(""), [said, setSaid] = useState("");
  return <Dialog title="Check a card" onClose={onClose}><Text label="Code on the card" value={code} onChange={(v) => { setCode(v.toUpperCase()); setSaid(""); }} maxLength={24} placeholder="GIFT-ABCD-EFGH-JKMN" />
    {said && <Note tone="ok">{said}</Note>}<Button kind="main" busy={!!busy} disabled={code.length < 12} onClick={async () => { const r = await act("gift.check", { code }); setSaid(r?.message ?? ""); }}>Check</Button></Dialog>;
}

function Careful({ c, what, onClose, onReady }: { c: Row; what: "code" | "cancel"; onClose: () => void; onReady: (r: Row) => void }) {
  const { act, busy } = useAct(), [f, set] = useForm<Row>({ reason: "", manager: "", manager_pin: "" }), lost = what === "code";
  const go = () => (lost ? act("gift.code", { card_no: c.card_no, ...f }) : act("gift.cancel", { card_no: c.card_no, ...f }));
  return (
    <Dialog title={lost ? `New code for ${c.card_no}` : `Cancel ${c.card_no}?`} onClose={onClose}>
      <p>{lost ? `Only for the guest who bought it or got it: ask for the names and the day. Whoever has the new code can spend ${pkr(c.balance)}. The old code stops working.` : `Only for a mistake. The card stops working and the guest gets ${pkr(c.value)} back.`}</p>
      {!lost && <Text label="Why?" value={f.reason} onChange={set("reason")} maxLength={120} placeholder="Wrong amount typed" />}
      <Approval permission="cash_out.approve" f={f as Row} set={set} />
      <div className="buttons"><Button onClick={onClose}>Back</Button><Button kind={lost ? "main" : "danger"} busy={!!busy} disabled={!lost && f.reason.trim().length < 3} onClick={async () => { const r = await go(); if (r) onReady(r); else set("manager_pin")(""); }}>{lost ? "Make a new code" : "Cancel this card"}</Button></div>
    </Dialog>
  );
}

function Ready({ r, onClose }: { r: Row; onClose: () => void }) {
  const c = r.card, [sure, setSure] = useState(false);
  return (
    <Dialog title={`Gift card of ${pkr(c.balance)}`} onClose={() => (sure ? onClose() : setSure(true))}>
      <Card className="soft gift"><b>{c.code}</b></Card>
      <Note tone={sure ? "bad" : "warn"}>{sure ? "Did you print or send it? After closing, nobody can see this code again." : "This code is shown only now. Print it or send it before you close this window."}</Note>
      <Button kind="main" icon="print" onClick={() => { printPage(cardPage(c)); setSure(true); }}>Print the card</Button>
      <a className="btn wide" href={`https://wa.me/?text=${encodeURIComponent(r.text)}`} target="_blank" rel="noreferrer" onClick={() => setSure(true)}>Send on WhatsApp</a>
      <Button onClick={onClose} disabled={!sure}>Done, close</Button>
    </Dialog>
  );
}

function cardPage(c: Row) {
  return `<!doctype html><meta charset="utf-8"><title>${esc(c.card_no)}</title><style>@page{margin:6mm}body{font:15px/1.45 Georgia,serif;color:#000;margin:0}.c{max-width:360px;margin:0 auto;border:3px double #000;padding:18px;text-align:center}h1{font-size:22px;margin:0}.v{font-size:32px;font-weight:700;margin:8px 0}.k{font:700 19px monospace;border:1px dashed #000;padding:8px 2px;margin:12px 0;white-space:nowrap}small{font-family:sans-serif;font-size:12px}</style><div class="c"><h1>Urban Tandoor</h1>Gift card<div class="v">${esc(pkr(c.balance))}</div>${c.for_name ? `<div>For <b>${esc(c.for_name)}</b></div>` : ""}${c.buyer ? `<div>From ${esc(c.buyer)}</div>` : ""}${c.message ? `<p>${esc(c.message)}</p>` : ""}<div class="k">${esc(c.code)}</div><small>Show this code when you pay, at every branch.<br>Keep it safe: it works like cash. ${esc(c.card_no)}</small></div>`;
}

/** On a bill: More > Pay with a gift card. */
export function PayGift({ b, onClose }: { b: Row; onClose: () => void }) {
  const { act, busy } = useAct(), [code, setCode] = useState("");
  return <Dialog title="Pay with a gift card" onClose={onClose}><Text label="Code on the card" autoFocus value={code} onChange={(v) => setCode(v.toUpperCase())} maxLength={24} placeholder="GIFT-ABCD-EFGH-JKMN" />
    <p className="muted small">The bill needs {pkr(b.balance)}. If the card has less, the guest pays the rest another way.</p>
    <Button kind="main" busy={!!busy} disabled={code.length < 12} onClick={async () => { if (await act("bill.gift", { bill_no: b.bill_no, code })) onClose(); }}>Use this card</Button></Dialog>;
}
