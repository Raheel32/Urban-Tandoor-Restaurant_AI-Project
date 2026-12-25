// Home: what needs somebody now, how the service is going, and the business today. The API leaves out what a role may not see.
import { howLong, pkr, plural } from "../format";
import type { IconName } from "../icons";
import { findItem } from "../nav";
import { useMay, useScreen, useShared } from "../state";
import { Loaded, Note, Page, Stat, type Tone } from "../ui";

interface CardInfo { label: string; value: React.ReactNode; note?: string; to: string; tone?: Tone; icon?: IconName }

export function Home() {
  const { me, go } = useShared(), may = useMay();
  const home = useScreen("home", {}, 10);
  const open = (to: string) => (may(...(findItem(to)?.may ?? [])) ? () => go(to) : undefined);
  const Cards = ({ list, className }: { list: CardInfo[]; className: string }) =>
    <div className={`grid even stats ${className}`}>{list.map((c) => <Stat key={c.label} label={c.label} value={c.value} note={c.note} tone={c.tone} icon={c.icon} onClick={open(c.to)} />)}</div>;
  return (
    <Loaded of={home}>{(d) => {
      const needs: CardInfo[] = [], now: CardInfo[] = [], business: CardInfo[] = [];
      if (d.new?.count) needs.push({ label: "New orders to accept", value: d.new.count, note: `Oldest waiting ${howLong(d.new.oldest)}`, to: "new-orders", tone: "warn", icon: "clock" });
      if (d.late?.count) needs.push({ label: "Late kitchen orders", value: d.late.count, note: `Longest ${howLong(d.late.longest)} over`, to: "kitchen", tone: "bad", icon: "late" });
      if (d.chats) needs.push({ label: "Customers waiting in chat", value: d.chats, to: "chats", tone: "warn", icon: "chat" });
      if (d.complaints) needs.push({ label: "Open complaints", value: d.complaints, note: "Needs a reply", to: "complaints", tone: "warn", icon: "warn" });
      if (d.stock && d.stock.low + d.stock.out) needs.push({ label: "Stock to reorder", value: d.stock.low + d.stock.out, note: d.stock.out ? `${d.stock.out} out of stock` : undefined, to: may("purchasing.manage") ? "purchasing" : "stock", tone: d.stock.out ? "bad" : "warn", icon: "stock" });
      if (d.cooking !== undefined) now.push({ label: "In the kitchen", value: d.cooking, to: may("kitchen.update") ? "kitchen" : "today", icon: "pot" });
      if (d.ready !== undefined) now.push({ label: "Ready", value: d.ready, to: may("orders.handover") ? "handover" : "kitchen", tone: d.ready ? "ok" : undefined, icon: "circle" });
      if (d.out !== undefined) now.push({ label: "Out for delivery", value: d.out, to: "handover", icon: "bike" });
      if (d.bookings) {
        now.push({ label: "Bookings today", value: d.bookings.count, note: d.bookings.next ? `Next at ${d.bookings.next}` : undefined, to: may("reservations.manage") ? "reservations" : "floor", icon: "book" });
        now.push({ label: "Seated now", value: d.bookings.seated, to: "floor", icon: "chair" });
      }
      if (d.sales !== undefined) business.push({ label: "Sales", value: pkr(d.sales), to: "today", icon: "cash" }, { label: "Completed orders", value: d.completed, to: "today", icon: "check" });
      if (d.unpaid) business.push({ label: "Unpaid bills", value: d.unpaid.count, note: d.unpaid.count ? `Worth ${pkr(d.unpaid.amount)}` : undefined, to: "bills", icon: "orders" });
      if (d.rating) business.push({ label: "Food rating", value: d.rating.food ?? "–", note: `From ${plural(d.rating.ratings, "rating")} in 7 days`, to: "ratings", icon: "star" });
      return (
        <Page title="Needs attention" sub={needs.length ? undefined : `Hello ${me.user.name.split(" ")[0]}`}>
          {needs.length ? <Cards list={needs} className={["one", "two", "two", "three", "four", "three"][needs.length] ?? "three"} /> : <Note tone="ok">All clear, nothing needs action.</Note>}
          {now.length > 0 && <><h2>Service now</h2><Cards list={now} className="five" /></>}
          {business.length > 0 && <><h2>Business today</h2><Cards list={business} className="four" /></>}
        </Page>
      );
    }}</Loaded>
  );
}
