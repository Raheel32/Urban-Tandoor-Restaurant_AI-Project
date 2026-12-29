// The building blocks of every screen (docs/STAFF_DASHBOARD.md): buttons, cards, small labels, forms, tables, windows.
import { createPortal } from "react-dom";
import { useContext, useEffect, useId, useRef, useState, type ReactNode } from "react";
import type { Row } from "./api";
import { pkr } from "./format";
import { Icon, type IconName } from "./icons";
import { HeadSlot, Messages, useMay, useShared } from "./state";

export type Tone = "plain" | "ok" | "warn" | "bad" | "info";

export function Button({ children, icon, kind = "plain", busy, wide, ...rest }: {
  children?: ReactNode; icon?: IconName; kind?: "main" | "plain" | "danger" | "quiet"; busy?: boolean; wide?: boolean;
} & React.ButtonHTMLAttributes<HTMLButtonElement>) {
  return (
    <button type="button" {...rest} disabled={rest.disabled || busy} aria-busy={busy || undefined}
      className={`btn ${kind}${wide ? " wide" : ""}${children ? "" : " square"} ${rest.className ?? ""}`}>
      {icon && <Icon name={icon} />}{children && <span>{children}</span>}
    </button>
  );
}

export const Pill = ({ tone = "plain", icon, children }: { tone?: Tone; icon?: IconName; children: ReactNode }) =>
  <span className={`pill ${tone}`}>{icon && <Icon name={icon} size={16} />}{children}</span>;

export const Card = ({ children, tone, className = "", ...rest }: { children: ReactNode; tone?: Tone } & React.HTMLAttributes<HTMLDivElement>) =>
  <div {...rest} className={`card ${tone ? `edge-${tone}` : ""} ${className}`}>{children}</div>;

/** A screen. Its heading and tabs come from the frame (app.tsx), so they stay in place while a screen loads. */
export function Page({ sub, actions, children }: { sub?: ReactNode; actions?: ReactNode; children: ReactNode }) {
  const slot = useContext(HeadSlot);
  return <>{actions && slot && createPortal(actions, slot)}{sub && <p className="muted">{sub}</p>}{children}</>;
}

export function Stat({ label, value, note, tone, icon, onClick }: {
  label: string; value: ReactNode; note?: ReactNode; tone?: Tone; icon?: IconName; onClick?: () => void;
}) {
  const inside = (
    <>
      <span className="stat-top">{tone && tone !== "plain" ? <Pill tone={tone} icon={icon}>{label}</Pill> : <span className="muted">{icon && <Icon name={icon} size={18} />}{label}</span>}
        {onClick && <Icon name="arrow" size={18} />}</span>
      <strong className={`stat-n ${tone ?? ""}`}>{value}</strong>
      {note && <span className="muted small">{note}</span>}
    </>
  );
  return onClick ? <button type="button" className="card stat link" onClick={onClick}>{inside}</button> : <div className="card stat">{inside}</div>;
}

export function Tabs<T extends string>({ value, onChange, options, label }: {
  value: T; onChange: (v: T) => void; options: [T, string, number?][]; label: string;
}) {
  return (
    <div className="tabs" role="group" aria-label={label}>
      {options.map(([v, text, n]) => <button key={v} type="button" aria-pressed={v === value} onClick={() => onChange(v)}>{text}{n !== undefined && <b>{n}</b>}</button>)}
    </div>
  );
}

// ---- forms
export function Field({ label, hint, children }: { label: string; hint?: ReactNode; children: ReactNode }) {
  return <label className="field"><span>{label}</span>{children}{hint && <small className="muted">{hint}</small>}</label>;
}
type InputProps = { label: string; hint?: ReactNode; value: string | number; onChange: (v: string) => void } &
  Omit<React.InputHTMLAttributes<HTMLInputElement>, "onChange" | "value">;
export const Text = ({ label, hint, value, onChange, ...rest }: InputProps) =>
  <Field label={label} hint={hint}><input type="text" autoComplete="off" {...rest} value={value} onChange={(e) => onChange(e.target.value)} /></Field>;
export const Num = (p: InputProps) => <Text type="number" inputMode="decimal" min={0} step="any" onWheel={(e) => e.currentTarget.blur()} {...p} />;
export function Select({ label, value, onChange, options, hint, ...rest }: {
  label: string; value: string; onChange: (v: string) => void; options: ([string, string] | string)[]; hint?: ReactNode;
} & Omit<React.SelectHTMLAttributes<HTMLSelectElement>, "onChange" | "value">) {
  return (
    <Field label={label} hint={hint}>
      <select {...rest} value={value} onChange={(e) => onChange(e.target.value)}>
        {options.map((o) => { const [v, t] = Array.isArray(o) ? o : [o, o]; return <option key={v} value={v}>{t}</option>; })}
      </select>
    </Field>
  );
}
export const Area = ({ label, hint, value, onChange, ...rest }: { label: string; hint?: ReactNode; value: string; onChange: (v: string) => void } &
  Omit<React.TextareaHTMLAttributes<HTMLTextAreaElement>, "onChange" | "value">) =>
  <Field label={label} hint={hint}><textarea rows={3} {...rest} value={value} onChange={(e) => onChange(e.target.value)} /></Field>;

export function Toggle({ label, on, onChange, disabled, hint }: { label: string; on: boolean; onChange: (v: boolean) => void; disabled?: boolean; hint?: ReactNode }) {
  return (
    <label className="toggle">
      <span><b>{label}</b>{hint && <small className="muted">{hint}</small>}</span>
      <input type="checkbox" role="switch" checked={on} disabled={disabled} onChange={(e) => onChange(e.target.checked)} />
    </label>
  );
}
export const Check = ({ label, on, onChange }: { label: ReactNode; on: boolean; onChange: (v: boolean) => void }) =>
  <label className="tick"><input type="checkbox" checked={on} onChange={(e) => onChange(e.target.checked)} /><span>{label}</span></label>;
export function Many({ label, value, onChange, options }: { label: string; value: string[]; onChange: (v: string[]) => void; options: [string, string][] }) {
  return (
    <fieldset className="many"><legend>{label}</legend>
      {options.map(([v, t]) => <Check key={v} label={t} on={value.includes(v)} onChange={(on) => onChange(on ? [...value, v] : value.filter((x) => x !== v))} />)}
    </fieldset>
  );
}

/** Small form state: const [f, set] = useForm({ name: "" });  set("name")(value) */
export function useForm<T extends Row>(start: T) {
  const [f, setAll] = useState<T>(start);
  const set = <K extends keyof T>(key: K) => (value: T[K]) => setAll((x) => ({ ...x, [key]: value }));
  return [f, set, setAll] as const;
}

/** "A manager must approve": nothing to type for somebody who may approve, else the manager's username and PIN. */
export function Approval({ permission, f, set }: { permission: string; f: Row; set: (key: any) => (v: any) => void }) {
  const may = useMay(), { me } = useShared();
  if (may(permission)) return <p className="muted small"><Icon name="circle" size={16} /> Approved by you ({me.user.name}).</p>;
  return (
    <div className="approval"><p className="small"><Icon name="lock" size={16} /> A manager must approve. Ask them to type their own username and PIN.</p>
      <div className="row two"><Text label="Manager username" value={f.manager ?? ""} onChange={set("manager")} autoCapitalize="none" />
        <Text label="Manager PIN" type="password" autoComplete="new-password" value={f.manager_pin ?? ""} onChange={set("manager_pin")} /></div>
    </div>
  );
}

// ---- messages and states
export const Note = ({ tone = "info", children, icon }: { tone?: Tone; children: ReactNode; icon?: IconName }) =>
  <div className={`note ${tone}`}><Icon name={icon ?? (tone === "ok" ? "circle" : tone === "bad" ? "late" : tone === "warn" ? "warn" : "info")} /><div>{children}</div></div>;
export const Empty = ({ title, children, icon = "circle" }: { title: string; children?: ReactNode; icon?: IconName }) =>
  <div className="card empty"><span><Icon name={icon} size={28} /></span><h2>{title}</h2>{children && <p className="muted">{children}</p>}</div>;

/** Shows grey boxes while loading, the problem if there is one, and then the screen. */
export function Loaded<T>({ of, children }: { of: { data: T | null; error: string | null; reload: () => void }; children: (data: T) => ReactNode }) {
  if (!of.data) return of.error
    ? <Empty title="This could not be loaded" icon="warn">{of.error}<br /><Button onClick={of.reload}>Try again</Button></Empty>
    : <div className="grid three" aria-busy="true" aria-label="Loading">{[1, 2, 3].map((i) => <div key={i} className="card ghost" />)}</div>;
  return <>{of.error && <Note tone="warn">{of.error} You see the last numbers.</Note>}{children(of.data)}</>;
}

export interface Column { key: string; label: string; right?: boolean; show?: (row: Row) => ReactNode; main?: boolean }
/** A table on wide screens; on a phone every row becomes a small card (the `main` column is its title). */
export function Table({ columns, rows, empty = "Nothing here.", onRow }: { columns: Column[]; rows: Row[]; empty?: string; onRow?: (r: Row) => void }) {
  if (!rows.length) return <p className="card muted">{empty}</p>;
  return (
    <div className="card table"><table>
      <thead><tr>{columns.map((c) => <th key={c.key} className={c.right ? "right" : ""}>{c.label}</th>)}</tr></thead>
      <tbody>{rows.map((r, i) => (
        <tr key={r.id ?? r.no ?? i} className={onRow ? "link" : ""} onClick={onRow && (() => onRow(r))}>
          {columns.map((c, j) => <td key={c.key} data-label={c.label} className={`${c.right ? "right" : ""}${c.main || (j === 0 && !columns.some((x) => x.main)) ? " main" : ""}`}>
            {c.show ? c.show(r) : r[c.key] ?? "–"}</td>)}
        </tr>))}</tbody>
    </table></div>
  );
}

/** A window on top of the page. Escape and the cross close it; the browser keeps the keyboard inside. */
export function Dialog({ title, onClose, children, wide }: { title: string; onClose: () => void; children: ReactNode; wide?: boolean }) {
  const ref = useRef<HTMLDialogElement>(null), id = useId(), messages = useContext(Messages);
  const before = useRef(messages[messages.length - 1]?.id ?? 0);
  const problem = [...messages].reverse().find((m) => m.tone === "bad" && m.id > before.current);   // the page's messages are behind this window
  useEffect(() => { const d = ref.current; if (d && !d.open) d.showModal(); return () => d?.close(); }, []);
  return (
    <dialog ref={ref} className={wide ? "wide" : ""} aria-labelledby={id} onCancel={(e) => { e.preventDefault(); onClose(); }}
      onMouseDown={(e) => e.target === ref.current && onClose()}>
      <div className="dialog-body"><header><h2 id={id}>{title}</h2><Button icon="close" kind="quiet" aria-label="Close" onClick={onClose} /></header>{problem && <div role="alert"><Note tone="bad">{problem.text}</Note></div>}{children}</div>
    </dialog>
  );
}

/** The ⋮ button with a short list of things to do. */
export function More({ label, items }: { label: string; items: ([string, () => void] | false | undefined)[] }) {
  const [open, setOpen] = useState(false), box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const away = (e: Event) => { if (e instanceof KeyboardEvent ? e.key === "Escape" : !box.current?.contains(e.target as Node)) setOpen(false); };
    document.addEventListener("pointerdown", away); document.addEventListener("keydown", away);
    return () => { document.removeEventListener("pointerdown", away); document.removeEventListener("keydown", away); };
  }, [open]);
  const shown = items.filter(Boolean) as [string, () => void][];
  if (!shown.length) return null;
  return (
    <div className="more" ref={box}><Button icon="more" aria-label={label} aria-expanded={open} onClick={() => setOpen(!open)} />
      {open && <div className="more-list">{shown.map(([t, f]) => <button key={t} type="button" onClick={() => { setOpen(false); f(); }}>{t}</button>)}</div>}</div>
  );
}

/** Amounts next to each other: a name, its value, and a bar as long as its part of the biggest one. */
export const Shares = ({ children }: { children: ReactNode }) => <div className="shares">{children}</div>;
export const Share = ({ name, note, value, part, n }: { name: string; note?: ReactNode; value: ReactNode; part: number; n: number }) =>
  <div><div className="total"><span><b>{name}</b> <small className="muted">{note}</small></span><b>{value}</b></div><i className={`shade-${Math.min(n, 2)}`} style={{ width: `${Math.max(0, Math.min(1, part)) * 100}%` }} /></div>;

/** The width of an element, so a chart is drawn in real pixels and its text keeps its size on a phone. */
function useWidth() {
  const ref = useRef<HTMLDivElement>(null), [width, set] = useState(0);
  useEffect(() => { const e = ref.current; if (!e) return; const o = new ResizeObserver(() => set(e.clientWidth)); o.observe(e); return () => o.disconnect(); }, []);
  return [ref, width] as const;
}

/** Two lines: these days (solid) and the same days a week before (dotted). Point at a day, or tap it, to read both. */
export function WeekChart({ rows, children }: { rows: { date: string; label: string; now: number; before: number }[]; children: ReactNode }) {
  const [box, width] = useWidth(), [pick, setPick] = useState<number | null>(null);
  const high = Math.max(...rows.flatMap((r) => [r.now, r.before]), 1), unit = 10 ** Math.floor(Math.log10(high)), top = [1, 2, 4, 5, 8, 10].map((x) => x * unit).find((x) => x >= high)!;
  const H = 200, left = 46, step = (width - left - 36) / Math.max(1, rows.length - 1), x = (i: number) => left + 12 + i * step, y = (v: number) => 20 + (1 - v / top) * (H - 50);
  const line = (key: "now" | "before") => rows.map((r, i) => `${i ? "L" : "M"}${x(i).toFixed(1)} ${y(r[key]).toFixed(1)}`).join("");
  const short = (v: number) => (v >= 1000 ? `${+(v / 1000).toFixed(1)}k` : `${v}`), best = rows.findIndex((r) => r.now === Math.max(...rows.map((z) => z.now))), last = rows.length - 1, on = pick === null ? null : rows[pick];
  return (
    <>
      <div className="legend"><span><i />Last 7 days</span><span><i className="dots" />7 days before</span></div>
      <div className="week-chart" ref={box} onPointerLeave={() => setPick(null)}>{width > 0 && <svg width={width} height={H} role="img" aria-label={`Sales per day, and a week before: ${rows.map((r) => `${r.label} ${pkr(r.now)}, before ${pkr(r.before)}`).join("; ")}`}>
        {[0, .25, .5, .75, 1].map((q) => <g key={q}><path className={q ? "grid-line" : "base-line"} d={`M${left} ${y(top * q)}H${width}`} /><text x={left - 8} y={y(top * q) + 4} textAnchor="end">{short(top * q)}</text></g>)}
        {pick !== null && <path className="pick-line" d={`M${x(pick)} 14V${H - 30}`} />}
        <path className="before" d={line("before")} /><path className="now" d={line("now")} />
        {rows.map((r, i) => (i === best || i === last || i === pick) && <circle key={i} cx={x(i)} cy={y(r.now)} r="5" className={i === last ? "open" : ""} />)}
        {pick === null && rows[best].now > 0 && best !== last && <text className="value" x={Math.max(x(best), left + 22)} y={y(rows[best].now) - 11} textAnchor="middle">{short(rows[best].now)}</text>}
        {rows.map((r, i) => <text key={r.date} className={i === last ? "value" : ""} x={x(i)} y={H - 8} textAnchor="middle">{r.label}</text>)}
        {rows.map((r, i) => <rect key={r.date} x={x(i) - step / 2} y="0" width={step} height={H} fill="transparent" onPointerEnter={() => setPick(i)} onPointerDown={() => setPick(i)} />)}
      </svg>}</div>
      <p className="muted">{on ? <><b>{on.label === "Today" ? "Today" : `${on.label} ${on.date.slice(8)}`}: {pkr(on.now)}</b> · a week before {pkr(on.before)}</> : children}</p>
    </>
  );
}

/** Bars with their value on top. One colour; the highest one is darker. */
export function Bars({ rows, money, label }: { rows: [string, number][]; money?: boolean; label: string }) {
  const top = Math.max(1, ...rows.map((r) => r[1]));
  const text = (n: number) => (money && n >= 1000 ? `${Math.round(n / 1000)}k` : n.toLocaleString("en-US"));
  return (
    <div className="bars" role="img" aria-label={`${label}: ${rows.map(([k, v]) => `${k} ${v}`).join(", ")}`}>
      {rows.map(([k, v], i) => <div key={i} title={`${k}: ${v.toLocaleString("en-US")}`}><small>{text(v)}</small>
        <i className={v === top ? "top" : ""} style={{ height: v > 0 ? `max(3px, calc((100% - 50px) * ${v / top}))` : 0 }} /><span>{k}</span></div>)}
    </div>
  );
}
export const Search = ({ value, onChange, placeholder }: { value: string; onChange: (v: string) => void; placeholder: string }) =>
  <div className="search"><Icon name="search" /><input type="search" aria-label={placeholder} placeholder={placeholder} value={value} onChange={(e) => onChange(e.target.value)} /></div>;

/** True on phones and small tablets, where a panel beside the page has no room. */
export function useNarrow() {
  const [narrow, set] = useState(() => matchMedia("(max-width: 1000px)").matches);
  useEffect(() => { const m = matchMedia("(max-width: 1000px)"), f = () => set(m.matches); m.addEventListener("change", f); return () => m.removeEventListener("change", f); }, []);
  return narrow;
}

/** Waits until the person stops typing before the search is sent. */
export function useSlow<T>(value: T, ms = 350): T {
  const [slow, set] = useState(value);
  useEffect(() => { const t = setTimeout(() => set(value), ms); return () => clearTimeout(t); }, [value, ms]);
  return slow;
}
