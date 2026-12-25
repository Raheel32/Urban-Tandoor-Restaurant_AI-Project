// Admin: people and what each role may do, and the log of who did what.
import { useState } from "react";
import type { Row } from "../api";
import { clock, day, plural, today, when } from "../format";
import { useAct, useScreen } from "../state";
import { Button, Check, Dialog, Loaded, Many, Note, Page, Pill, Search, Select, Table, Tabs, Text, Toggle, useForm } from "../ui";

export function Staff() {
  const screen = useScreen("staff"), [tab, setTab] = useState<"people" | "roles">("people"), [search, setSearch] = useState(""), [role, setRole] = useState(""), [edit, setEdit] = useState<Row | null>(null);
  return (
    <Loaded of={screen}>{(d) => {
      const label = Object.fromEntries(d.roles.map((r: Row) => [r.id, r.label])), w = search.trim().toLowerCase();
      const rows = d.users.filter((u: Row) => (!role || u.role === role) && (!w || `${u.name} ${u.username}`.toLowerCase().includes(w)));
      return (
        <Page title="Staff" sub="People, their PINs, and what each role may do" actions={<Button kind="main" icon="add" onClick={() => setEdit({})}>Add person</Button>}>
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
      <Select label="Role" value={f.role} onChange={set("role")} options={roles} /><Many label="Branches (none = all)" value={f.branch_ids} onChange={set("branch_ids")} options={places} />
      {old ? <><Toggle label="Can log in" on={f.active} onChange={set("active")} /><Button kind="main" busy={busy === "staff.save"} onClick={async () => { if (await act("staff.save", f)) onClose(); }}>Save changes</Button><hr />
        <div className="row end"><div style={{ flex: "1 1 200px" }}><Text label="New PIN (also unlocks the account)" type="password" autoComplete="new-password" value={f.pin} onChange={set("pin")} /></div><Button busy={busy === "staff.pin"} disabled={f.pin.length < d.min_pin} onClick={async () => { if (await act("staff.pin", { username: f.username, pin: f.pin })) set("pin")(""); }}>Set PIN</Button></div></>
        : <><Text label={`First PIN (at least ${d.min_pin} characters)`} type="password" autoComplete="new-password" value={f.pin} onChange={set("pin")} hint="Tell them in person. They can change it themselves." /><Button kind="main" busy={busy === "staff.add"} disabled={!f.name.trim() || !f.username.trim() || f.pin.length < d.min_pin} onClick={async () => { if (await act("staff.add", f)) onClose(); }}>Add person</Button></>}
    </Dialog>
  );
}
function Roles({ d }: { d: Row }) { const [role, setRole] = useState("manager"), r = d.roles.find((x: Row) => x.id === role); return <><Tabs label="Role" value={role} onChange={setRole} options={d.roles.map((x: Row) => [x.id, x.label])} /><RoleForm key={role + r.permissions.length} r={r} all={d.permissions} /></>; }
function RoleForm({ r, all }: { r: Row; all: Record<string, string> }) {
  const { act, busy } = useAct(), [has, setHas] = useState<string[]>(r.permissions), admin = r.id === "admin";
  return (
    <div className="card"><Note>{admin ? "An admin always has every permission, so nobody can lock the restaurant out." : `What a ${r.label.toLowerCase()} may do. A change counts from their next click.`}</Note>
      <div className="grid two" style={{ gap: "0 24px" }}>{Object.entries(all).map(([p, text]) => admin ? <p key={p}>{text}</p> : <Check key={p} label={text} on={has.includes(p)} onChange={(on) => setHas(on ? [...has, p] : has.filter((x) => x !== p))} />)}</div>
      {!admin && <Button kind="main" busy={!!busy} onClick={() => act("role.save", { role: r.id, permissions: has })}>Save {r.label.toLowerCase()}</Button>}</div>
  );
}

const GROUPS: [string, string][] = [["", "Everything"], ["orders", "Orders"], ["bookings", "Bookings and tables"], ["bills", "Bills and payments"], ["days", "Day close"], ["stock", "Stock and purchasing"], ["staff", "Logins and staff"], ["ai", "Ask AI"], ["accounts", "Customer accounts"], ["chats", "Customer chats"], ["complaints", "Complaints"], ["ratings", "Ratings"], ["loyalty", "Loyalty points"], ["riders", "Riders"], ["leads", "Leads downloads"]];
export function Activity() {
  const [date, setDate] = useState(today()), [group, setGroup] = useState(""), [who, setWho] = useState(""), screen = useScreen("activity", { day: date, group });
  return (
    <Page title="Activity" sub="Who did what, and when. Nobody can change this log.">
      <div className="card"><div className="row two end"><Text label="Day" type="date" max={today()} value={date} onChange={(v) => v && setDate(v)} /><Select label="Type" value={group} onChange={setGroup} options={GROUPS} /><Text label="Person or number" value={who} onChange={setWho} placeholder="Sana, or ORD-2026-…" /></div></div>
      <Loaded of={screen}>{(d) => {
        const w = who.trim().toLowerCase(), rows: Row[] = d.rows.filter((r: Row) => !w || `${r.by} ${r.ref} ${r.detail}`.toLowerCase().includes(w)), hours = [...new Set(rows.map((r) => r.at.slice(11, 13)))];
        return <><p className="muted">{plural(rows.length, "entry", "entries")} on {day(d.day)}: this branch, plus logins and staff changes</p>{hours.map((h) => <section key={h} className="stack"><h2>{h}:00</h2><div className="card"><div className="list">{rows.filter((r) => r.at.slice(11, 13) === h).map((r, i) => <div key={i} className="list-row"><span><b>{r.what}</b>{r.ref && ` · ${r.ref}`}<br /><small className="muted">{r.by}{r.detail && ` · ${r.detail}`}</small></span><small className="muted">{clock(r.at)}</small></div>)}</div></div></section>)}{!rows.length && <p className="card muted">Nothing logged for this choice.</p>}</>;
      }}</Loaded>
    </Page>
  );
}
