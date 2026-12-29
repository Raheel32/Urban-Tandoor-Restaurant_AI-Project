// Banners at the top of the ordering app: photos the restaurant uploads, then the deals (app/banners.py).
import { useState } from "react";
import { API, type Row } from "../api";
import { day, today } from "../format";
import { useAct, useScreen, useShared } from "../state";
import { Button, Card, Check, Dialog, Loaded, Note, Page, Pill, Select, Text, Toggle, useForm } from "../ui";

const MOST_BYTES = 4_000_000;

export function Banners() {
  const screen = useScreen("banners"), { act, busy } = useAct(), [edit, setEdit] = useState<Row | null>(null), [gone, setGone] = useState<Row | null>(null);
  return (
    <Loaded of={screen}>{(d) => (
      <Page sub="Customers see these first when they open the ordering app" actions={<Button kind="main" icon="add" disabled={d.rows.length >= d.most} onClick={() => setEdit({})}>New banner</Button>}>
        <Card><Toggle label="Show my deals too" hint="Deals that can be ordered now come after your photos, at most four. New deals appear by themselves." on={d.show_deals} disabled={!d.all_branches || !!busy} onChange={(on) => act("banner.deals", { on })} />
          <p className="muted small">{d.shown.length ? `Customers see now: ${d.shown.map((x: Row) => x.title).join(", ")}.` : "Customers see no banner now."}</p></Card>
        {!d.rows.length && <Card className="empty"><h2>No photo banners yet</h2><p className="muted">Add a photo of a dish or an offer. A wide photo works best.</p></Card>}
        <div className="grid two">{d.rows.map((b: Row) => <Card key={b.id} className="banner"><img src={API + b.image} alt={b.title} />
          <div className="row between"><h2>{b.title}</h2><Pill tone={b.on && !b.over ? "ok" : "warn"}>{b.over ? "Over" : b.on ? "On" : "Off"}</Pill></div>
          <p className="muted small">{[b.text, b.link === "dish" ? `Opens ${b.dish ?? "a dish that is gone"}` : b.link === "deals" ? "Opens the deals" : "Opens nothing", b.until && `Until ${day(b.until)}`, b.everywhere ? "Every branch" : "This branch"].filter(Boolean).join(" · ")}</p>
          <div className="buttons"><Button onClick={() => setEdit(b)}>Change</Button><Button icon="trash" onClick={() => setGone(b)}>Delete</Button></div></Card>)}</div>
        {edit && <Form key={edit.id ?? "new"} b={edit} d={d} onClose={() => setEdit(null)} />}
        {gone && <Dialog title={`Delete ${gone.title}?`} onClose={() => setGone(null)}><p>The photo is deleted too. You can also switch the banner off and keep it for later.</p><div className="buttons"><Button onClick={() => setGone(null)}>Keep it</Button><Button kind="danger" busy={!!busy} onClick={async () => { if (await act("banner.delete", { id: gone.id })) setGone(null); }}>Delete banner</Button></div></Dialog>}
      </Page>)}</Loaded>
  );
}

function Form({ b, d, onClose }: { b: Row; d: Row; onClose: () => void }) {
  const { act, busy } = useAct(), { say } = useShared();
  const [f, set] = useForm<Row>({ title: b.title ?? "", text: b.text ?? "", link: b.link ?? "", dish_id: b.dish_id ?? "", on: b.on ?? true, until: b.until ?? "", everywhere: b.everywhere ?? false, image: "" });
  const pick = (file?: File) => { if (!file) return; if (file.size > MOST_BYTES) return say("The photo is too big (4 MB at most).", "bad"); const r = new FileReader(); r.onload = () => set("image")(String(r.result)); r.readAsDataURL(file); };
  const seen = f.image || (b.image ? API + b.image : "");
  return (
    <Dialog title={b.id ? `Change ${b.title}` : "New banner"} onClose={onClose}>
      <div className="banner">{seen && <img src={seen} alt="How the banner is cut" />}</div>
      <label className="stack" style={{ gap: 6 }}><b>{seen ? "Choose another photo" : "Photo"}</b><input type="file" accept="image/png,image/jpeg,image/webp" onChange={(e) => pick(e.target.files?.[0])} /><small className="muted">JPG or PNG, wide, 4 MB at most. Use your own photos or ones you may use.</small></label>
      <Text label="Title" value={f.title} onChange={set("title")} maxLength={40} placeholder="Friday BBQ night" />
      <Text label="Small text (optional)" value={f.text} onChange={set("text")} maxLength={80} />
      <Select label="When a customer taps it" value={f.link} onChange={set("link")} options={[["", "Nothing opens"], ["dish", "Open a dish"], ["deals", "Open the deals"]]} />
      {f.link === "dish" && <Select label="Dish" value={f.dish_id} onChange={set("dish_id")} options={[["", "Choose the dish"], ...d.dishes.map((x: Row) => [x.id, x.name] as [string, string])]} />}
      <Text label="Last day (optional)" type="date" min={today()} value={f.until} onChange={set("until")} hint="After this day it disappears by itself." />
      {d.all_branches && <Check label="Show it at every branch" on={f.everywhere} onChange={set("everywhere")} />}
      <Toggle label="Switched on" on={f.on} onChange={set("on")} />
      {b.link === "dish" && !b.dish && <Note tone="warn">The dish of this banner is gone. Choose another one.</Note>}
      <Button kind="main" busy={!!busy} disabled={!seen || f.title.trim().length < 3 || (f.link === "dish" && !f.dish_id)} onClick={async () => { if (await act("banner.save", { id: b.id, ...f })) onClose(); }}>Save banner</Button>
    </Dialog>
  );
}
