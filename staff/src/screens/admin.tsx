// Admin: people and what each role may do, and the log of who did what.
import { useState } from "react";
import type { Row } from "../api";
import { clock, day, plural, today, when } from "../format";
import { useAct, useScreen } from "../state";
import { Button, Card, Check, Dialog, Loaded, Many, Note, Num, Page, Pill, Search, Select, Stat, Table, Tabs, Text, Toggle, useForm } from "../ui";

export function Staff() {
  const screen = useScreen("staff"), [tab, setTab] = useState<"people" | "roles">("people"), [search, setSearch] = useState(""), [role, setRole] = useState(""), [edit, setEdit] = useState<Row | null>(null);
  return (
    <Loaded of={screen}>{(d) => {
      const label = Object.fromEntries(d.roles.map((r: Row) => [r.id, r.label])), w = search.trim().toLowerCase();
      const rows = d.users.filter((u: Row) => (!role || u.role === role) && (!w || `${u.name} ${u.username}`.toLowerCase().includes(w)));
      return (
        <Page sub="People, their PINs, and what each role may do" actions={<Button kind="main" icon="add" onClick={() => setEdit({})}>Add person</Button>}>
          <Tabs label="Part" value={tab} onChange={setTab} options={[["people", "People", d.users.length], ["roles", "Roles & permissions"]]} />
          {tab === "people" ? <><div className="row"><Search value={search} onChange={setSearch} placeholder="Search by name" /><select aria-label="Role" style={{ width: "auto" }} value={role} onChange={(e) => setRole(e.target.value)}><option value="">All roles</option>{d.roles.map((r: Row) => <option key={r.id} value={r.id}>{r.label}</option>)}</select></div>
            <Table rows={rows} empty="Nobody matches." columns={[{ key: "name", label: "Name", show: (u) => <>{u.name}<small className="muted"><br />{u.username}</small></> }, { key: "role", label: "Role", show: (u) => label[u.role] ?? u.role }, { key: "branch_ids", label: "Branches", show: (u) => u.branch_ids.map((b: string) => d.branches[b] ?? b).join(", ") || "All" }, { key: "last_login_at", label: "Last login", show: (u) => when(u.last_login_at) },
              { key: "active", label: "Status", show: (u) => { const locked = u.locked_until && new Date(u.locked_until) > new Date(); return <Pill tone={!u.active ? "plain" : locked ? "bad" : "ok"}>{!u.active ? "Off" : locked ? `Locked until ${clock(u.locked_until)}` : "Active"}</Pill>; } }, { key: "do", label: "", right: true, show: (u) => <Button icon="edit" onClick={() => setEdit(u)}>Edit</Button> }]} /></>
            : <Roles d={d} />}
          {edit && <Person u={edit} d={d} onClose={() => setEdit(null)} />}
        </Page>
      );
    }}</Loaded>
  );
}
function Person({ u, d, onClose }: { u: Row; d: Row; onClose: () => void }) {
  const { act, busy } = useAct(), old = !!u.username, [f, set] = useForm({ username: u.username ?? "", name: u.name ?? "", role: u.role ?? "waiter", branch_ids: (u.branch_ids ?? []) as string[], active: u.active ?? true, pin: "" });
  const roles = d.roles.map((r: Row) => [r.id, r.label] as [string, string]), places = Object.entries(d.branches) as [string, string][];
  return (
    <Dialog title={old ? u.name : "Add a person"} onClose={onClose}>
      {!old && <div className="row two"><Text label="Full name" value={f.name} onChange={set("name")} /><Text label="Username" value={f.username} onChange={set("username")} autoCapitalize="none" placeholder="sana.k" /></div>}
      <div><Select label="Role" value={f.role} onChange={set("role")} options={roles} />{JOB[f.role] && <p className="muted small">{JOB[f.role]}</p>}</div><Many label="Branches (none = all)" value={f.branch_ids} onChange={set("branch_ids")} options={places} />
      {old ? <><Toggle label="Can log in" on={f.active} onChange={set("active")} /><Button kind="main" busy={busy === "staff.save"} onClick={async () => { if (await act("staff.save", f)) onClose(); }}>Save changes</Button><hr />
        <div className="row end"><div style={{ flex: "1 1 200px" }}><Text label="New PIN (also unlocks the account)" type="password" autoComplete="new-password" value={f.pin} onChange={set("pin")} /></div><Button busy={busy === "staff.pin"} disabled={f.pin.length < d.min_pin} onClick={async () => { if (await act("staff.pin", { username: f.username, pin: f.pin })) set("pin")(""); }}>Set PIN</Button></div></>
        : <><Text label={`First PIN (at least ${d.min_pin} characters)`} type="password" autoComplete="new-password" value={f.pin} onChange={set("pin")} hint="Tell them in person. They can change it themselves." /><Button kind="main" busy={busy === "staff.add"} disabled={!f.name.trim() || !f.username.trim() || f.pin.length < d.min_pin} onClick={async () => { if (await act("staff.add", f)) onClose(); }}>Add person</Button></>}
    </Dialog>
  );
}
/** What each job is about, in one line (docs/ROLES.md). */
const JOB: Record<string, string> = {
  kitchen: "Cooks the orders, prints the tickets, looks after the stock.", cashier: "Takes orders and money, bills, gift cards, riders' cash, starts the day.",
  waiter: "Tables: takes orders, serves, prints the bill. The cashier takes the money.", host: "Seats guests and takes table bookings.",
  care: "Talks to customers: chats, complaints, phone orders, first-time online orders, bookings, lost PINs.",
  manager: "Runs the branch: everything except staff accounts, salaries and profit.", admin: "The owner: everything.",
};
function Roles({ d }: { d: Row }) { const [role, setRole] = useState("manager"), r = d.roles.find((x: Row) => x.id === role); return <><Tabs label="Role" value={role} onChange={setRole} options={d.roles.map((x: Row) => [x.id, x.label])} /><RoleForm key={role + r.permissions.length} r={r} all={d.permissions} /></>; }
function RoleForm({ r, all }: { r: Row; all: Record<string, string> }) {
  const { act, busy } = useAct(), [has, setHas] = useState<string[]>(r.permissions), admin = r.id === "admin";
  return (
    <div className="card"><Note>{admin ? "An admin always has every permission, so nobody can lock the restaurant out." : `What a ${r.label.toLowerCase()} may do. A change counts from their next click.`}</Note>
      <div className="grid two" style={{ gap: "0 24px" }}>{Object.entries(all).map(([p, text]) => admin ? <p key={p}>{text}</p> : <Check key={p} label={text} on={has.includes(p)} onChange={(on) => setHas(on ? [...has, p] : has.filter((x) => x !== p))} />)}</div>
      {!admin && <Button kind="main" busy={!!busy} onClick={() => act("role.save", { role: r.id, permissions: has })}>Save {r.label.toLowerCase()}</Button>}</div>
  );
}

const GROUPS: [string, string][] = [["", "Everything"], ["orders", "Orders"], ["bookings", "Bookings and tables"], ["bills", "Bills and payments"], ["days", "Day close"], ["stock", "Stock and purchasing"], ["staff", "Logins and staff"], ["ai", "Ask AI"], ["accounts", "Customer accounts"], ["chats", "Customer chats"], ["complaints", "Complaints"], ["ratings", "Ratings"], ["loyalty", "Loyalty points"], ["riders", "Riders"], ["leads", "Leads downloads"], ["menu", "Menu and branches"]];
// ---------------------------------------------------------------- Branches
export function Branches() {
  const screen = useScreen("branches", {}, 30), [address, setAddress] = useState<Row | null>(null), [tables, setTables] = useState<string | null>(null);
  return (
    <Page sub="Every branch at a glance, its address and its tables">
      <Loaded of={screen}>{(d) => { const one = d.rows.find((b: Row) => b.id === tables); return (<>
        <div className="grid two branches">{d.rows.map((b: Row) => <Card key={b.id}>
          <div className="row between"><h2>{b.name}</h2><Pill tone={b.accepting ? "ok" : "bad"} icon={b.accepting ? "circle" : "pause"}>{b.accepting ? "Taking orders" : "Not taking orders"}</Pill></div>
          <p>{b.address || "No address yet"}</p><p className="muted small">{b.hours} {b.day_open ? "The day is started." : "The day is not started."}</p>
          <div className="grid three stats"><Stat label="Orders today" value={b.orders_today} /><Stat label="Dishes on sale" value={b.on_sale} /><Stat label="Tables" value={b.table_count} note={`${b.seats} seats`} /><Stat label="Delivery areas" value={b.areas} /><Stat label="Staff" value={b.staff} /></div>
          <div className="buttons"><Button icon="chair" onClick={() => setTables(b.id)}>Tables</Button><Button icon="pin" onClick={() => setAddress(b)}>Change address</Button></div></Card>)}</div>
        <Note>Prices, opening hours and delivery areas are under Store settings: choose the branch at the top first.</Note>
        {address && <Address b={address} onClose={() => setAddress(null)} />}
        {one && <BranchTables b={one} onClose={() => setTables(null)} />}</>); }}</Loaded>
    </Page>
  );
}
function Address({ b, onClose }: { b: Row; onClose: () => void }) {
  const { act, busy } = useAct(), [text, setText] = useState(b.address ?? "");
  return <Dialog title={`Address of ${b.name}`} onClose={onClose}><Text label="Address" hint="Customers see it on the website, in the app and in the chat." value={text} onChange={setText} maxLength={200} /><Button kind="main" busy={!!busy} disabled={text.trim().length < 8 || text === b.address} onClick={async () => { if (await act("branch.address", { branch_id: b.id, address: text })) onClose(); }}>Save address</Button></Dialog>;
}
function BranchTables({ b, onClose }: { b: Row; onClose: () => void }) {
  const { act, busy } = useAct(), [edit, setEdit] = useState<string | null>(null), [f, set, all] = useForm<Row>({ label: "", seats: "4", area: "", active: true }), [add, addSet] = useForm<Row>({ seats: "4", area: "Main hall" });
  const open = (t: Row) => { setEdit(edit === t.table_id ? null : t.table_id); all({ label: t.label, seats: String(t.seats), area: t.area ?? "", active: t.active }); };
  return (
    <Dialog title={`Tables at ${b.name}`} onClose={onClose}>
      <section className="card soft"><h3>Add a table</h3><div className="row two end"><Num label="Seats" min={1} max={30} step={1} value={add.seats} onChange={addSet("seats")} /><Text label="Area" value={add.area} onChange={addSet("area")} maxLength={40} /></div><Button icon="add" busy={busy === "table.add"} disabled={!Number(add.seats)} onClick={() => act("table.add", { branch_id: b.id, seats: Number(add.seats), area: add.area })}>Add table</Button></section>
      <div className="list">{b.tables.map((t: Row) => <div key={t.table_id}><button type="button" className="list-row" aria-expanded={edit === t.table_id} onClick={() => open(t)}><span><b>{t.label}</b> <small className="muted">{t.area}</small></span><span>{t.active ? `${t.seats} seats` : <Pill tone="warn">Not in use</Pill>}</span></button>
        {edit === t.table_id && <div className="card soft"><div className="row three"><Text label="Name" value={f.label} onChange={set("label")} maxLength={40} /><Num label="Seats" min={1} max={30} step={1} value={f.seats} onChange={set("seats")} /><Text label="Area" value={f.area} onChange={set("area")} maxLength={40} /></div><Toggle label="In use" hint="Off: nobody can be seated or booked here." on={f.active} onChange={set("active")} />
          <Button kind="main" busy={busy === "table.save"} disabled={!Number(f.seats)} onClick={async () => { if (await act("table.save", { table_id: t.table_id, ...f, seats: Number(f.seats) })) setEdit(null); }}>Save table</Button></div>}</div>)}</div>
    </Dialog>
  );
}

export function Activity() {
  const [date, setDate] = useState(today()), [group, setGroup] = useState(""), [who, setWho] = useState(""), screen = useScreen("activity", { day: date, group });
  return (
    <Page sub="Who did what, and when. Nobody can change this log.">
      <div className="card"><div className="row two end"><Text label="Day" type="date" max={today()} value={date} onChange={(v) => v && setDate(v)} /><Select label="Type" value={group} onChange={setGroup} options={GROUPS} /><Text label="Person or number" value={who} onChange={setWho} placeholder="Sana, or ORD-2026-…" /></div></div>
      <Loaded of={screen}>{(d) => {
        const w = who.trim().toLowerCase(), rows: Row[] = d.rows.filter((r: Row) => !w || `${r.by} ${r.ref} ${r.detail}`.toLowerCase().includes(w)), hours = [...new Set(rows.map((r) => r.at.slice(11, 13)))];
        return <><p className="muted">{plural(rows.length, "entry", "entries")} on {day(d.day)}: this branch, plus logins and staff changes</p>{hours.map((h) => <section key={h} className="stack"><h2>{h}:00</h2><div className="card"><div className="list">{rows.filter((r) => r.at.slice(11, 13) === h).map((r, i) => <div key={i} className="list-row"><span><b>{r.what}</b>{r.ref && ` · ${r.ref}`}<br /><small className="muted">{r.by}{r.detail && ` · ${r.detail}`}</small></span><small className="muted">{clock(r.at)}</small></div>)}</div></div></section>)}{!rows.length && <p className="card muted">Nothing logged for this choice.</p>}</>;
      }}</Loaded>
    </Page>
  );
}
