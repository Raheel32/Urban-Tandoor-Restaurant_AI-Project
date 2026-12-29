// How numbers, times and names are written, in one place.
export const pkr = (n: unknown) => `PKR ${num(n)}`;
export const num = (n: unknown) => Number(n ?? 0).toLocaleString("en-US", { maximumFractionDigits: 2 });
export const short = (no: string) => `#${no.slice(-4)}`;                          // ORD-2026-000014 -> #0014
export const clock = (iso?: string | null) => (iso ? iso.slice(11, 16) : "");
export const when = (iso?: string | null) => (iso ? `${day(iso)}, ${clock(iso)}` : "–");

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
export function day(iso?: string | null): string {
  if (!iso) return "–";
  const [y, m, d] = iso.slice(0, 10).split("-").map(Number);
  return `${d} ${MONTHS[m - 1]} ${y}`;
}
/** 45 -> "45 min", 200 -> "3 h 20 min", 13215 -> "9 d 4 h" */
export function howLong(minutes?: number | null): string {
  if (minutes === null || minutes === undefined) return "? min";
  const d = Math.floor(minutes / 1440), h = Math.floor((minutes % 1440) / 60), m = Math.floor(minutes % 60);
  if (d) return h ? `${d} d ${h} h` : `${d} d`;
  if (h) return m ? `${h} h ${m} min` : `${h} h`;
  return `${m} min`;
}
export const nice = (s: string) => { const t = s.replace(/_/g, " "); return t.charAt(0).toUpperCase() + t.slice(1); };
export const plural = (n: number, one: string, many = `${one}s`) => `${num(n)} ${n === 1 ? one : many}`;
const DAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];
export const weekday = (iso: string, long = false) => { const d = DAYS[new Date(`${iso.slice(0, 10)}T00:00:00Z`).getUTCDay()]; return long ? d : d.slice(0, 3); };
/** "Tuesday 29 Dec 2026" */
export const longDay = (iso = today()) => `${weekday(iso, true)} ${day(iso)}`;
export const greeting = () => { const h = new Date(Date.now() + 5 * 3600e3).getUTCHours(); return h < 5 || h >= 17 ? "Good evening" : h < 12 ? "Good morning" : "Good afternoon"; };
/** Today in the restaurant's time zone (Pakistan), whatever the computer's clock is set to. */
export const today = (add = 0) => new Date(Date.now() + 5 * 3600e3 + add * 86400e3).toISOString().slice(0, 10);
