// Home: the sales, what waits for somebody, how the service is going, and what sells. The API leaves out what a role may not see.
import { MyDays } from "./schedule";
import type { Row } from "../api";
import { findItem, type Item } from "../nav";
import { clock, greeting, howLong, longDay, num, pkr, plural, weekday } from "../format";
import { useAct, useMay, useScreen, useShared } from "../state";
import { Button, Card, Loaded, Share, Shares, Stat, WeekChart, type Tone } from "../ui";
import { TYPE } from "./orders";

interface Waiting { n: number; what: string; note: string; to: string; button: string; tone: Tone }

/** One line per kind of work, the most urgent first. */
function waitingList(d: Row, may: (...p: string[]) => boolean): Waiting[] {
  const list: (Waiting | false | 0 | undefined)[] = [
    d.new?.count && { n: d.new.count, what: "New orders", note: d.new.oldest ? `Oldest waiting ${howLong(d.new.oldest)}` : "Just arrived", to: "board", button: "Open", tone: "warn" },
    d.late?.count && { n: d.late.count, what: "Late in the kitchen", note: `Longest ${howLong(d.late.longest)} late`, to: "board", button: "See", tone: "bad" },
    d.calls && { n: d.calls, what: "Tables calling", note: "Want the bill or a waiter", to: "floor", button: "See", tone: "warn" },
    d.chats && { n: d.chats, what: "Customers in chat", note: "Asked for a real person", to: "chats", button: "Reply", tone: "warn" },
    d.complaints && { n: d.complaints, what: "Complaints", note: "Need a reply", to: "complaints", button: "Reply", tone: "warn" },
    d.suggestions && { n: d.suggestions, what: "Suggestions", note: "From the suggestion box", to: "suggestions", button: "Read", tone: "plain" },
    may("floor.manage") && d.ready && { n: d.ready, what: "Ready to serve", note: "The kitchen is finished", to: "board", button: "See", tone: "ok" },
    d.stock && d.stock.low + d.stock.out > 0 && { n: d.stock.low + d.stock.out, what: "Items low in stock", note: d.stock.out ? `${d.stock.out} ran out` : "Below the reorder level",
      to: may("purchasing.manage") ? "purchasing" : "stock", button: may("purchasing.manage") ? "Reorder" : "See", tone: d.stock.out ? "bad" : "warn" }];
  return list.filter(Boolean) as Waiting[];
}

/** Today against the same weekday last week, up to the same time of day. */
function Against({ now, last }: { now: number; last: Row }) {
  const day = `last ${weekday(last.date, true)}`;
  if (!last.sales) return <p>No sales {day} by this time</p>;
  const p = Math.round(((now - last.sales) / last.sales) * 100);
  return <p className="against">{p !== 0 && <b className={p > 0 ? "up" : "down"}>{num(Math.abs(p))}% {p > 0 ? "up" : "down"}</b>}<span>{p === 0 ? `The same as ${day} at this time` : `on ${day} at this time`}</span></p>;
}

function SalesChart({ days, last }: { days: Row[]; last: Row }) {
  const now = days.reduce((s, d) => s + d.sales, 0);
  const before = days.slice(0, -1).reduce((s, d) => s + d.before, 0) + last.sales;      // last week's today only up to this time: a fair comparison
  const p = before ? Math.round(((now - before) / before) * 1000) / 10 : null;
  return (
    <Card>
      <h2>Sales, this week and last week</h2>
      <WeekChart rows={days.map((d, i) => ({ date: d.date, label: i === days.length - 1 ? "Today" : weekday(d.date), now: d.sales, before: d.before }))}>
        <b>{pkr(now)}</b> in the last 7 days{p !== null && p !== 0 && `, ${Math.abs(p)}% ${p > 0 ? "up" : "down"}`}. Today is not finished yet.</WeekChart>
    </Card>
  );
}

export function Home() {
  const { me, go } = useShared(), may = useMay(), home = useScreen("home", {}, 10);
  return (
    <>
      <header className="page-head"><h1>{greeting()}, {me.user.name.split(" ")[0]}</h1><p className="muted">{longDay()}</p></header>
      <Loaded of={home}>{(d) => <>{d.me && <Attend me={d.me} />}{d.me?.shifts?.length > 0 && <MyDays days={d.me.shifts} />}<MyWork /><Numbers d={d} may={may} go={go} /></>}</Loaded>
    </>
  );
}

/** The screens each job works with, one tap from Home. Managers and admins have the menu. */
const WORK: Record<string, string[]> = {
  kitchen: ["kitchen-display", "board", "stock", "purchasing", "stock-count"], cashier: ["new-order", "board", "bills", "riders", "gift-cards"],
  waiter: ["floor", "new-order", "board", "bills"], host: ["floor", "reservations"],
  care: ["chats", "complaints", "board", "new-order", "reservations", "customers"],
};
function MyWork() {
  const { me, go } = useShared(), may = useMay();
  const items = (WORK[me.user.role] ?? []).map(findItem).filter((i): i is Item => !!i && may(...i.may));
  return items.length ? <nav className="my-work" aria-label="Your screens">{items.map((i, n) => <Button key={i.path} kind={n ? "plain" : "main"} className="big" onClick={() => go(i.path)}>{i.label}</Button>)}</nav> : null;
}

/** Check in and out: everybody for themselves, with the time of the server. */
function Attend({ me }: { me: Row }) {
  const { act, busy } = useAct();
  return (
    <section className="card attend" aria-label="Attendance"><span className="grow"><b>{me.in ? `Checked in since ${clock(me.since)}${me.branch ? ` in ${me.branch}` : ""}` : me.minutes ? "You are checked out" : "You are not checked in"}</b><small className="muted">{me.minutes ? `${howLong(me.minutes)} worked today` : "Press Check in when you start to work"}</small></span>
      <Button kind={me.in ? "plain" : "main"} icon="clock" busy={!!busy} onClick={() => act(me.in ? "attendance.out" : "attendance.in")}>{me.in ? "Check out" : "Check in"}</Button></section>
  );
}

function Numbers({ d, may, go }: { d: Row; may: (...p: string[]) => boolean; go: (to: string) => void }) {
  const waiting = waitingList(d, may), money = d.sales !== undefined;
  const now = ([[d.cooking, "In the kitchen"], [d.ready, "Ready", "ok"], [d.out, "Out for delivery"], [d.bookings?.count, "Bookings today"], [d.bookings?.seated, "Bookings seated"], [money ? undefined : d.completed, "Completed today"]] as [number | undefined, string, string?][])
    .filter(([n]) => n !== undefined);
  return may("reports.view") ? <WithTrends>{(t) => page(t)}</WithTrends> : page(null);

  function page(t: Row | null) {
    const more = t && t.last_week.completed ? d.completed - t.last_week.completed : null;
    return (
      <>
        {(money || d.rating) && <div className="flow">
          {money && <section className="card hero"><h2>Sales today</h2><strong>{pkr(d.sales)}</strong>{t && <Against now={d.sales} last={t.last_week} />}</section>}
          {money && d.completed !== undefined && <Stat label="Completed orders" value={num(d.completed)} note={more ? `${num(Math.abs(more))} ${more > 0 ? "more" : "fewer"} than last ${weekday(t!.last_week.date, true)}` : "Today"} onClick={may("orders.view") ? () => go("today") : undefined} />}
          {d.unpaid && <Stat label="Unpaid bills" value={num(d.unpaid.count)} note={d.unpaid.count ? `Worth ${pkr(d.unpaid.amount)}` : "All paid"} onClick={() => go("bills")} />}
          {d.rating && <Stat label="Food rating" value={d.rating.food ? <>{d.rating.food} <small className="muted">of 5</small></> : "–"} note={`${plural(d.rating.ratings, "rating")} in 7 days`} onClick={() => go("ratings")} />}
        </div>}
        <div className="flow">
          {t && <div className="wide"><SalesChart days={t.days} last={t.last_week} /></div>}
          <Card className="waiting"><h2>Waiting for you</h2>
            {waiting.length ? <div className="list">{waiting.map((w, i) => <div key={w.what} className="list-row"><b className={`badge ${w.tone}`}>{w.n}</b><span className="grow"><b>{w.what}</b><small className={w.tone === "bad" ? "bad-text" : "muted"}>{w.note}</small></span>
              <Button kind={i === 0 ? "main" : "plain"} aria-label={`${w.button}: ${w.what}`} onClick={() => go(w.to)}>{w.button}</Button></div>)}</div>
              : <p className="muted">All clear. Nothing needs you right now.</p>}</Card>
        </div>
        {now.length > 0 && <section className="card service" aria-label="Service now">{now.map(([n, what, tone]) => <span key={what}><b className={tone && n ? `${tone}-text` : ""}>{n}</b>{what}</span>)}</section>}
        <div className="flow">
          {d.types && <Card><h2>How people ordered today</h2>{d.types.length ? <Shares>{d.types.map((x: Row, i: number) => <Share key={x.type} n={i} name={TYPE[x.type]?.[0] ?? x.type} note={plural(x.orders, "order")} value={pkr(x.sales)} part={x.sales / (d.types[0].sales || 1)} />)}</Shares> : <p className="muted">No completed orders yet.</p>}</Card>}
          {d.best && <Card><h2>Best sellers today</h2>{d.best.length ? <ol className="ranking">{d.best.map((b: Row) => <li key={b.dish}><b>{b.dish}</b><span className="muted">{num(b.sold)} sold</span></li>)}</ol> : <p className="muted">No completed orders yet.</p>}</Card>}
          {d.stock && <Card><h2>Low stock</h2>{d.stock.rows.length ? <ul className="ranking plain">{d.stock.rows.map((s: Row) => <li key={s.name}><b>{s.name}</b><span className="muted">{num(s.left)} {s.unit} left</span><span className={`pill ${s.out ? "bad" : "warn"}`}>{s.out ? "Out" : "Low"}</span></li>)}</ul> : <p className="muted">Everything is above its reorder level.</p>}
            {d.stock.low + d.stock.out > d.stock.rows.length && <button type="button" className="link-btn" onClick={() => go("stock")}>See all {num(d.stock.low + d.stock.out)}</button>}</Card>}
        </div>
      </>
    );
  }
}

/** The chart is asked for less often than the rest: last week does not change. */
function WithTrends({ children }: { children: (t: Row | null) => React.ReactNode }) {
  const t = useScreen("trends", {}, 120);
  return <>{children(t.data)}</>;
}
