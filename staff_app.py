"""
Urban Tandoor STAFF app: new orders, kitchen display, pickup & delivery, today's list.

    streamlit run staff_app.py --server.port 8502          (the customer chat keeps running on 8501)

A separate app from the customer chat on purpose: customers never see staff screens, and the staff app can use a database
user with more rights. Every button calls app/orders.py, the same rules as the API and the chatbot.

    New orders  : accept or reject what customers placed (PENDING)
    Kitchen     : what is cooking (CONFIRMED) and what is ready (READY); "Ready", "Undo", "Cancel"
    Pickup & delivery : hand over pickup / dine-in orders, send delivery orders out, mark them delivered
    Today       : every order of the day with totals
    Floor       : every table now (free / reserved soon / occupied); seat bookings and walk-ins, clear tables
    Reservations: bookings by day; seat, no-show, cancel; take a booking by phone
    Bills       : bill orders or a whole table; discount, tip, cash/card/online, split, void, receipt
    Day Close   : Start Day (opening cash), cash in/out, blind count, Close Day, past days
"""
import hmac
import os
from collections import Counter
from datetime import timedelta

import streamlit as st

try:                                                    # Streamlit Cloud secrets -> environment (as in streamlit_app.py)
    for _key, _value in st.secrets.items():
        if isinstance(_value, (str, int, float, bool)):
            os.environ.setdefault(_key, str(_value))
except Exception:
    pass

from app import config                                  # noqa: E402  (must come after the secrets are loaded)
from app import db as dbmod                             # noqa: E402
from app import orders as svc                           # noqa: E402
from app import bills as bil                            # noqa: E402
from app import days as dys                             # noqa: E402
from app import reservations as rsv                     # noqa: E402
from app.money import money, out                        # noqa: E402
from app.indexes import ensure_service_setup            # noqa: E402
from chatbot import health                              # noqa: E402
from chatbot.catalog import Catalog                     # noqa: E402
from chatbot.clock import now_pkt                       # noqa: E402

REFRESH_SECONDS = int(os.getenv("STAFF_REFRESH_SECONDS", "10"))     # 0 = no automatic refresh
REJECT_REASONS = ["Item not available", "Kitchen too busy", "Could not reach the customer", "Outside delivery area",
                  "Duplicate order", "Other"]
VIEWS = ["New orders", "Kitchen", "Pickup & delivery", "Floor", "Reservations", "Bills", "Day Close", "Today"]
DISCOUNT_REASONS = ["Regular guest", "Complaint", "Staff meal", "Bank promotion", "Manager offer", "Other"]
VOID_REASONS = ["Wrong order billed", "Customer left without paying", "Duplicate bill", "Other"]
STATE_BADGE = {"free": "🟢 Free", "reserved": "🟡 Reserved soon", "occupied": "🔴 Occupied", "inactive": "⚪ Not in use"}
CANCEL_REASONS = ["Guest called to cancel", "Restaurant closed", "Booked by mistake", "Other"]
TYPE_ICON = {"pickup": "🛍️", "dine_in": "🍽️", "delivery": "🛵"}

st.set_page_config(page_title="Urban Tandoor · Staff", page_icon="🧑‍🍳", layout="wide")


# ---------------------------------------------------------------- access
def require_access() -> None:
    code_needed = config.STAFF_ACCESS_CODE
    if not code_needed or st.session_state.get("staff_ok"):
        return
    st.title("🧑‍🍳 Urban Tandoor · Staff")
    code = st.text_input("Staff access code", type="password")
    if code:
        if hmac.compare_digest(code.encode(), code_needed.encode()):
            st.session_state.staff_ok = True
            st.rerun()
        st.error("Incorrect access code.")
    st.stop()


def connect():
    if "db" not in st.session_state:
        db = dbmod.get_db()
        check = health.check_data(Catalog(db), config.MONGODB_DB, config.MONGODB_URI)
        if not check.ok:
            st.error(check.owner)                       # staff see the precise cause
            st.stop()
        try:
            ensure_service_setup(db)                    # indexes + tables; idempotent (see RESERVATIONS.md section 7)
        except Exception:
            pass
        st.session_state.db = db
    return st.session_state.db


# ---------------------------------------------------------------- actions (button callbacks)
def flash(kind: str, text: str) -> None:
    st.session_state.setdefault("flashes", []).append((kind, text))


def act(order_no: str, status: str, reason_key: str | None = None) -> None:
    ss = st.session_state
    reason = None
    if reason_key:
        choice = ss.get(f"{reason_key}_choice") or ""
        extra = (ss.get(f"{reason_key}_text") or "").strip()
        reason = f"{choice}: {extra}" if choice == "Other" or extra else choice
        reason = reason.strip(": ") or None
    try:
        svc.change_status(ss.db, order_no, status, by=ss.get("staff_name") or "staff", reason=reason)
        flash("success", f"{order_no}: {status.replace('_', ' ').lower()}.")
    except svc.OrderError as exc:
        flash("error", str(exc))


def _reason(key: str) -> str | None:
    ss = st.session_state
    choice, extra = ss.get(f"{key}_choice") or "", (ss.get(f"{key}_text") or "").strip()
    return (f"{choice}: {extra}" if extra else choice).strip(": ") or None


def res_act(reservation_no: str, status: str, reason_key: str | None = None) -> None:
    ss = st.session_state
    try:
        rsv.change_status(ss.db, reservation_no, status, by=ss.get("staff_name") or "staff",
                          reason=_reason(reason_key) if reason_key else None)
        flash("success", f"{reservation_no}: {status.replace('_', ' ').lower()}.")
    except rsv.ReservationError as exc:
        flash("error", str(exc))


def do_walk_in(branch_id: str, table_nos: list | None = None) -> None:
    """table_nos = the table(s) staff picked on a card; None = let the system choose."""
    ss = st.session_state
    try:
        res = rsv.seat_walk_in(ss.db, branch=branch_id, party_size=ss.get("wi_party", 2), guest_name=ss.get("wi_name") or None,
                               table_nos=table_nos, by=ss.get("staff_name") or "staff")
        flash("success", f"Walk-in seated at {', '.join(f'Table {n}' for n in res['table_nos'])} ({res['reservation_no']}).")
    except rsv.ReservationError as exc:
        flash("error", str(exc))


def do_booking(branch_id: str, table_nos: list | None = None) -> None:
    """table_nos = the table(s) staff picked on a card; None = let the system choose."""
    ss = st.session_state
    try:
        res = rsv.create_reservation(ss.db, branch=branch_id, date=ss["nb_date"].isoformat(), time=ss["nb_time"],
                                     party_size=ss.get("nb_party", 2), guest_name=ss.get("nb_name"), phone=ss.get("nb_phone"),
                                     note=ss.get("nb_note") or None, table_nos=table_nos, staff=True, source="staff",
                                     by=ss.get("staff_name") or "staff")
        flash("success", f"Booked {res['reservation_no']}: {res['date']} {res['time']}, "
                         f"{', '.join(f'Table {n}' for n in res['table_nos'])}.")
    except rsv.ReservationError as exc:
        flash("error", str(exc))


def table_picker(branch_id: str, party: int, prefix: str, verb: str, callback, date=None, time=None) -> None:
    """Cards of the FREE tables that suit this many guests (4 guests -> 4-seat tables, 6 guests -> 6-seat tables),
    each with a button that books / seats there. Falls back to the next size up, then to joined neighbouring tables."""
    try:
        opts = rsv.table_options(st.session_state.db, branch=branch_id, party_size=party, date=date, time=time)
    except rsv.ReservationError as exc:
        st.warning(str(exc))
        return
    when = "now" if date is None else f"at {time} on {date}"
    if opts["tables"]:
        if opts["best_fit"]:
            st.caption(f"Free {opts['size']}-seat tables for {party} guests {when}:")
        else:
            st.info(f"No {opts['best_size']}-seat table is free {when}. These {opts['size']}-seat tables are free:")
        choices = [([t["table_no"]], t["label"] if t["label"] == f"Table {t['table_no']}" else f"{t['label']} (Table {t['table_no']})",
                    f"{t['seats']} seats · {t['area']}") for t in opts["tables"]]
    elif opts["joined"]:
        st.info(f"No single table seats {party} guests. Free neighbouring tables that can be joined {when}:")
        choices = [(g["table_nos"], "Tables " + " + ".join(str(n) for n in g["table_nos"]), f"{g['seats']} seats together")
                   for g in opts["joined"]]
    else:
        st.warning(f"No table for {party} guests is free {when}.")
        return
    cols = st.columns(4)
    for i, (nos, title, detail) in enumerate(choices):
        with cols[i % 4].container(border=True):
            st.markdown(f"**{title}**  \n🟢 {detail}")
            st.button(f"{verb} here", key=f"{prefix}_{'_'.join(str(n) for n in nos)}", on_click=callback, args=(branch_id, nos))


# ---------------------------------------------------------------- one order card
def accepted_minutes(order: dict, now) -> int | None:
    accepted = next((h["at"] for h in reversed(order.get("status_history", [])) if h["status"] == svc.CONFIRMED), None)
    return svc.minutes_since(accepted, now)


def order_card(order: dict, now, buttons: list, cancel: bool = False, reject: bool = False) -> None:
    no, kind = order["order_no"], order["order_type"]
    with st.container(border=True):
        age = svc.minutes_since(order.get("created_at"), now)
        st.markdown(f"**{TYPE_ICON.get(kind, '')} {no}** · {svc.ORDER_TYPE_LABELS[kind]} · "
                    f"{svc.status_label(order)} · {age if age is not None else '?'} min ago")
        who = order["customer"]["name"] + (f" · {order['customer']['phone']}" if order["customer"].get("phone") else "")
        where = {"dine_in": f"Table {order.get('table_no')}", "delivery": (order.get("delivery") or {}).get("address", ""),
                 "pickup": "Pickup at counter"}[kind]
        st.caption(f"{who}  \n{where}")
        for ln in order["lines"]:
            extras = f" + {', '.join(a['name'] for a in ln['add_ons'])}" if ln.get("add_ons") else ""
            st.markdown(f"- **{ln['qty']} × {ln['item_name']}**{svc.size_suffix(ln.get('size'))}{extras}" + (f"  \n  _{ln['notes']}_" if ln.get("notes") else ""))
        if order.get("note"):
            st.warning(f"Note: {order['note']}")
        if order["status"] == svc.CONFIRMED and order.get("estimated_minutes"):
            cooking = accepted_minutes(order, now)
            if cooking is not None and cooking > order["estimated_minutes"]:
                st.error(f"Late: cooking for {cooking} min (estimate {order['estimated_minutes']} min)")
        fee = f" + delivery PKR {order['delivery_fee_pkr']:,}" if order.get("delivery_fee_pkr") is not None else ""
        st.caption(f"PKR {order['subtotal_pkr']:,}{fee} · {order.get('payment', {}).get('method', '')}")
        cols = st.columns(max(len(buttons), 1))
        for col, (label, status) in zip(cols, buttons):
            col.button(label, key=f"{no}_{status}", on_click=act, args=(no, status), type="primary")
        for allowed, status, title in ((reject, svc.REJECTED, "Reject"), (cancel, svc.CANCELLED, "Cancel order")):
            if allowed:
                with st.expander(title):
                    key = f"{no}_{status}_reason"
                    st.selectbox("Reason", REJECT_REASONS, key=f"{key}_choice")
                    st.text_input("Details (optional)", key=f"{key}_text")
                    st.button(f"Confirm: {title.lower()}", key=f"{no}_{status}_go", on_click=act, args=(no, status, key))


# ---------------------------------------------------------------- views
def view_new(db, branch_id, now) -> None:
    pending = svc.list_orders(db, branch_id=branch_id, statuses=[svc.PENDING], oldest_first=True)
    if not pending:
        st.info("No new orders. New orders from the chat appear here.")
    for order in pending:
        order_card(order, now, [("Accept", svc.CONFIRMED)], reject=True)


def view_kitchen(db, branch_id, now) -> None:
    cooking = svc.list_orders(db, branch_id=branch_id, statuses=[svc.CONFIRMED], oldest_first=True)
    ready = svc.list_orders(db, branch_id=branch_id, statuses=[svc.READY], oldest_first=True)
    to_make = Counter()
    for order in cooking:
        for ln in order["lines"]:
            to_make[ln["item_name"]] += ln["qty"]
    if to_make:
        st.caption("Still to make: " + " · ".join(f"{qty} × {name}" for name, qty in to_make.most_common()))
    left, right = st.columns(2)
    with left:
        st.subheader(f"Cooking ({len(cooking)})")
        for order in cooking:
            order_card(order, now, [("Ready", svc.READY)], cancel=True)
    with right:
        st.subheader(f"Ready ({len(ready)})")
        for order in ready:
            order_card(order, now, [("Undo: back to cooking", svc.CONFIRMED)])


def view_handover(db, branch_id, now) -> None:
    ready = svc.list_orders(db, branch_id=branch_id, statuses=[svc.READY], oldest_first=True)
    out = svc.list_orders(db, branch_id=branch_id, statuses=[svc.OUT_FOR_DELIVERY], oldest_first=True)
    left, right = st.columns(2)
    with left:
        st.subheader(f"Ready ({len(ready)})")
        for order in ready:
            if order["order_type"] == "delivery":
                order_card(order, now, [("Out for delivery", svc.OUT_FOR_DELIVERY)])
            else:
                label = "Served" if order["order_type"] == "dine_in" else "Handed over"
                order_card(order, now, [(label, svc.COMPLETED)])
    with right:
        st.subheader(f"Out for delivery ({len(out)})")
        for order in out:
            order_card(order, now, [("Delivered", svc.COMPLETED)])


def view_today(db, branch_id, now) -> None:
    today = now.date().isoformat()
    rows = svc.list_orders(db, branch_id=branch_id, business_date=today, limit=500)
    done = [o for o in rows if o["status"] == svc.COMPLETED]
    a, b, c, d = st.columns(4)
    a.metric("Orders today", len(rows))
    b.metric("Completed", len(done))
    c.metric("Rejected / cancelled", sum(o["status"] in (svc.REJECTED, svc.CANCELLED) for o in rows))
    d.metric("Completed sales", f"PKR {sum(o['total_pkr'] for o in done):,}")
    if rows:
        st.dataframe([{"Order": o["order_no"], "Time": (o.get("created_at") or "")[11:16],
                       "Type": svc.ORDER_TYPE_LABELS[o["order_type"]], "Customer": o["customer"]["name"],
                       "Status": svc.status_label(o), "Total (PKR)": o["total_pkr"], "Source": o.get("source")}
                      for o in rows], hide_index=True)
    st.caption("Sales here are order totals of completed orders (no tax or payment reconciliation yet; that comes with "
               "billing and Day Close).")


def booking_line(res: dict) -> str:
    guest = res["guest"]["name"] + (f" · {res['guest']['phone']}" if res["guest"].get("phone") else "")
    tables = ", ".join(f"Table {n}" for n in res["table_nos"])
    return f"**{res['time']}** · {res['party_size']} guests · {tables} · {guest}  \n{res['reservation_no']} · {rsv.STATUS_TEXT[res['status']]}"


def view_floor(db, branch_id, now) -> None:
    tables = rsv.floor(db, branch_id)
    states = Counter(t["state"] for t in tables)
    st.caption(" · ".join(f"{STATE_BADGE[s]} {states[s]}" for s in ("free", "reserved", "occupied", "inactive") if states[s]))
    with st.expander("Seat walk-in guests"):
        a, b = st.columns(2)
        party = a.number_input("Guests", min_value=1, max_value=60, value=2, key="wi_party")
        b.text_input("Name (optional)", key="wi_name")
        table_picker(branch_id, int(party), "wi_pick", "Seat", do_walk_in)
        st.button("Seat now (system picks the table)", key="wi_go", on_click=do_walk_in, args=(branch_id,))
    cols = st.columns(4)
    for i, t in enumerate(tables):
        with cols[i % 4].container(border=True):
            st.markdown(f"**{t['label']}** · {t['seats']} seats  \n{STATE_BADGE[t['state']]}")
            seated, nxt = t["seated"], t["next_booking"]
            if seated:
                mins = svc.minutes_since(seated.get("seated_at"), now)
                st.caption(f"{seated['guest']['name']} · {seated['party_size']} guests · {mins} min")
                st.button("Clear table", key=f"clear_{seated['reservation_no']}_{t['table_no']}", on_click=res_act,
                          args=(seated["reservation_no"], rsv.COMPLETED))
            elif t["open_orders"]:
                st.caption("Dine-in order open: " + ", ".join(t["open_orders"]))
            if nxt and not seated:
                joined = f" · joined: {' + '.join(str(n) for n in nxt['table_nos'])}" if len(nxt["table_nos"]) > 1 else ""
                st.caption(f"Next: {nxt['time']} · {nxt['guest']['name']} · {nxt['party_size']} guests{joined}")
                if t["state"] == "reserved":
                    x, y = st.columns(2)
                    x.button("Seat", key=f"seat_{nxt['reservation_no']}_{t['table_no']}", on_click=res_act,
                             args=(nxt["reservation_no"], rsv.SEATED))
                    y.button("No-show", key=f"noshow_{nxt['reservation_no']}_{t['table_no']}", on_click=res_act,
                             args=(nxt["reservation_no"], rsv.NO_SHOW))
            elif nxt and seated:
                st.caption(f"Next booking {nxt['time']}")


def view_reservations(db, branch_id, now) -> None:
    rsv.expire_no_shows(db, branch_id=branch_id)
    day = st.date_input("Day", value=now.date(), min_value=now.date() - timedelta(days=30),
                        max_value=now.date() + timedelta(days=config.RES_MAX_DAYS_AHEAD), key="res_day")
    with st.expander("New booking (phone or at the counter)"):
        times = [f"{h:02d}:{m:02d}" for h in range(24) for m in range(0, 60, config.RES_SLOT_MINUTES)]
        a, b, c = st.columns(3)
        when = a.date_input("Date", value=day, key="nb_date")
        at_time = b.selectbox("Time", times, index=times.index("20:00") if "20:00" in times else 0, key="nb_time")
        party = c.number_input("Guests", min_value=1, max_value=60, value=2, key="nb_party")
        d, e = st.columns(2)
        d.text_input("Guest name", key="nb_name")
        e.text_input("Mobile number", key="nb_phone")
        st.text_input("Note (optional)", key="nb_note")
        table_picker(branch_id, int(party), "nb_pick", "Book", do_booking, date=when.isoformat(), time=at_time)
        st.button("Book (system picks the table)", key="nb_go", on_click=do_booking, args=(branch_id,))
    rows = rsv.list_reservations(db, branch_id=branch_id, date=day.isoformat())
    if not rows:
        st.info("No bookings on this day.")
    for res in rows:
        no = res["reservation_no"]
        with st.container(border=True):
            st.markdown(booking_line(res))
            if res.get("note"):
                st.warning(f"Note: {res['note']}")
            if res["status"] == rsv.BOOKED:
                x, y = st.columns(2)
                x.button("Seat", key=f"r_seat_{no}", on_click=res_act, args=(no, rsv.SEATED), type="primary")
                y.button("No-show", key=f"r_noshow_{no}", on_click=res_act, args=(no, rsv.NO_SHOW))
                with st.expander("Cancel booking"):
                    key = f"r_cancel_{no}"
                    st.selectbox("Reason", CANCEL_REASONS, key=f"{key}_choice")
                    st.text_input("Details (optional)", key=f"{key}_text")
                    st.button("Confirm: cancel booking", key=f"{key}_go", on_click=res_act, args=(no, rsv.CANCELLED, key))
            elif res["status"] == rsv.SEATED:
                st.button("Clear table", key=f"r_clear_{no}", on_click=res_act, args=(no, rsv.COMPLETED))


# ---------------------------------------------------------------- bills
def _staff() -> str:
    return st.session_state.get("staff_name") or "staff"


def make_bill(order_nos=None, reservation_no=None) -> None:
    ss = st.session_state
    try:
        b = bil.create_bill(ss.db, order_nos=order_nos, reservation_no=reservation_no, by=_staff())
        ss["bill_pick"] = b["bill_no"]
        flash("success", f"Bill {b['bill_no']} made: PKR {b['total']:,}.")
    except bil.BillError as exc:
        flash("error", str(exc))


def bill_discount(bill_no: str, remove: bool = False) -> None:
    ss, k = st.session_state, f"{bill_no}_disc"
    try:
        if remove:
            bil.apply_discount(ss.db, bill_no, kind="none", by=_staff())
        else:
            reason = ss.get(f"{k}_reason")
            if ss.get(f"{k}_detail"):
                reason = f"{reason}: {ss[f'{k}_detail']}"
            bil.apply_discount(ss.db, bill_no, kind=ss.get(f"{k}_kind", "percent"), value=ss.get(f"{k}_value"),
                               reason=reason, approved_by=ss.get(f"{k}_approver"), manager_code=ss.get(f"{k}_code"),
                               by=_staff())
        flash("success", f"{bill_no}: discount {'removed' if remove else 'applied'}.")
        for key in (f"{bill_no}_amount", f"{bill_no}_received"):     # the balance changed: start the payment form fresh
            ss.pop(key, None)
    except bil.BillError as exc:
        flash("error", str(exc))


def _tip_amount(bill_no: str, amount) -> float:
    ss = st.session_state
    choice = ss.get(f"{bill_no}_tipchoice", "No tip")
    if choice == "Other amount":
        return float(ss.get(f"{bill_no}_tipother") or 0)
    if choice.endswith("%"):
        return out(money(amount) * money(choice[:-1]) / 100)
    return 0


def bill_pay(bill_no: str) -> None:
    ss = st.session_state
    method = {"Cash": "cash", "Card": "card", "Online": "online"}[ss.get(f"{bill_no}_method", "Cash")]
    amount = ss.get(f"{bill_no}_amount")
    try:
        b = bil.record_payment(ss.db, bill_no, method=method, amount=amount, tip=_tip_amount(bill_no, amount),
                               received=ss.get(f"{bill_no}_received") if method == "cash" else None,
                               reference=ss.get(f"{bill_no}_ref") if method != "cash" else None, by=_staff())
        last = b["payments"][-1]
        change = f" Change: PKR {last['change']:,}." if method == "cash" and last.get("change") else ""
        flash("success", f"{bill_no}: PKR {last['amount']:,} by {bil.METHODS[method]} taken.{change} "
                         + ("Bill is fully PAID." if b["status"] == bil.PAID else f"Still to pay: PKR {b['balance']:,}."))
        for key in (f"{bill_no}_amount", f"{bill_no}_received", f"{bill_no}_ref", f"{bill_no}_tipother"):
            ss.pop(key, None)
    except (bil.BillError, dys.DayError) as exc:
        flash("error", str(exc))


def bill_void(bill_no: str) -> None:
    ss, k = st.session_state, f"{bill_no}_void"
    reason = ss.get(f"{k}_reason")
    if ss.get(f"{k}_detail"):
        reason = f"{reason}: {ss[f'{k}_detail']}"
    try:
        b = bil.void_bill(ss.db, bill_no, reason=reason, approved_by=ss.get(f"{k}_approver"),
                          manager_code=ss.get(f"{k}_code"), by=_staff())
        refunded = sum(r["amount"] + r.get("tip", 0) for r in b.get("refunds", []))
        flash("success", f"{bill_no} is void." + (f" Refund PKR {refunded:,} to the customer." if refunded else ""))
        ss.pop("bill_pick", None)
    except (bil.BillError, dys.DayError) as exc:
        flash("error", str(exc))


def approval_fields(key: str) -> None:
    a, b = st.columns(2)
    a.text_input("Approved by (manager)", key=f"{key}_approver")
    if config.MANAGER_CODE:
        b.text_input("Manager code", type="password", key=f"{key}_code")


def bill_panel(bill: dict, day_open: bool) -> None:
    no = bill["bill_no"]
    left, right = st.columns([5, 4])
    with left:
        st.code(bil.receipt_text(bill), language=None)
        st.download_button("Download receipt", bil.receipt_text(bill), file_name=f"{no}.txt", key=f"{no}_dl")
        if bill.get("delivery_fee_note"):
            st.caption(bill["delivery_fee_note"])
    with right:
        st.metric("Still to pay (PKR)", f"{bill['balance']:,}", help=f"Total {bill['total']:,} · paid {bill['paid']:,}")
        if bill["status"] == bil.UNPAID and not bill.get("payments"):
            with st.expander("Discount" + (f" (now {bill['discount']['amount']:,})" if bill.get("discount") else "")):
                k = f"{no}_disc"
                a, b = st.columns(2)
                a.radio("Type", ["percent", "amount"], key=f"{k}_kind", horizontal=True,
                        format_func=lambda x: "%" if x == "percent" else "PKR")
                b.number_input("Value", min_value=0.0, step=5.0, key=f"{k}_value")
                c, d = st.columns(2)
                c.selectbox("Reason", DISCOUNT_REASONS, key=f"{k}_reason")
                d.text_input("Details (optional)", key=f"{k}_detail")
                approval_fields(k)
                x, y = st.columns(2)
                x.button("Apply discount", key=f"{k}_go", on_click=bill_discount, args=(no,))
                if bill.get("discount"):
                    y.button("Remove discount", key=f"{k}_rm", on_click=bill_discount, args=(no, True))
        if not day_open:
            st.warning("Start Day (Day Close screen) before taking payments.")
        else:
            method = st.radio("Payment method", ["Cash", "Card", "Online"], key=f"{no}_method", horizontal=True)
            amount = st.number_input("Amount towards the bill (PKR)", min_value=0.0, max_value=float(bill["balance"]),
                                     value=float(bill["balance"]), step=10.0, key=f"{no}_amount")
            tips = ["No tip", *[f"{p}%" for p in config.TIP_PRESETS], "Other amount"]
            choice = st.selectbox("Tip", tips, key=f"{no}_tipchoice")
            if choice == "Other amount":
                st.number_input("Tip (PKR)", min_value=0.0, step=10.0, key=f"{no}_tipother")
            tip = _tip_amount(no, amount)
            if method == "Cash":
                received = st.number_input("Cash received (PKR)", min_value=0.0, value=float(amount + tip), step=100.0,
                                           key=f"{no}_received")
                st.caption(f"Change to give back: **PKR {max(0, out(money(received) - money(amount) - money(tip))):,}**"
                           + (f" (incl. tip {tip:,})" if tip else ""))
            else:
                st.text_input("Card slip / transfer reference (optional)", key=f"{no}_ref")
            st.button(f"Take payment: PKR {out(money(amount) + money(tip)):,}", key=f"{no}_pay", on_click=bill_pay,
                      args=(no,), type="primary")
        parts = st.number_input("Split equally between", min_value=1, max_value=30, value=1, key=f"{no}_parts")
        if parts > 1:
            shares = bil.split(st.session_state.db, no, int(parts))
            st.caption("Each person pays: " + " · ".join(f"PKR {s:,}" for s in shares)
                       + ". Take one payment per person (any method).")
        with st.expander("Void bill"):
            k = f"{no}_void"
            a, b = st.columns(2)
            a.selectbox("Reason", VOID_REASONS, key=f"{k}_reason")
            b.text_input("Details (optional)", key=f"{k}_detail")
            approval_fields(k)
            if bill.get("payments"):
                st.caption("Money already taken will be refunded and recorded in today's Day Close.")
            st.button("Confirm: void this bill", key=f"{k}_go", on_click=bill_void, args=(no,))


def view_bills(db, branch_id, now) -> None:
    day_open = dys.current_day(db, branch_id) is not None
    if not day_open:
        st.warning("The day has not been started at this branch: bills can be made, but payments wait for **Start Day** "
                   "(Day Close screen).")
    ready = bil.unbilled_orders(db, branch_id)
    st.subheader(f"Ready to bill ({len(ready)})")
    tables: dict = {}
    for o in ready:
        if o.get("reservation_no"):
            tables.setdefault(o["reservation_no"], []).append(o)
    for res_no, group in tables.items():
        nos = ", ".join(str(n) for n in sorted({o["table_no"] for o in group if o.get("table_no")}))
        total = sum(o["subtotal_pkr"] for o in group)
        c1, c2 = st.columns([4, 1])
        c1.markdown(f"🍽️ **Table {nos}** · {group[0]['customer']['name']} · {len(group)} order(s) · PKR {total:,}")
        c2.button("Bill table", key=f"billres_{res_no}", on_click=make_bill, kwargs={"reservation_no": res_no})
    for o in ready:
        if o.get("reservation_no"):
            continue
        c1, c2 = st.columns([4, 1])
        c1.markdown(f"{TYPE_ICON.get(o['order_type'], '')} **{o['order_no']}** · {svc.ORDER_TYPE_LABELS[o['order_type']]} · "
                    f"{o['customer']['name']} · PKR {o['total_pkr']:,} · {svc.status_label(o)}")
        c2.button("Bill", key=f"bill_{o['order_no']}", on_click=make_bill, kwargs={"order_nos": [o["order_no"]]})
    if not ready:
        st.caption("Nothing waiting. New orders appear here until they are billed.")

    open_bills = bil.list_bills(db, branch_id=branch_id, statuses=list(bil.OPEN_BILL_STATUSES))
    st.subheader(f"Open bills ({len(open_bills)})")
    if open_bills:
        labels = {b["bill_no"]: f"{b['bill_no']} · {b['customer']} · PKR {b['balance']:,} to pay"
                  + (" (part paid)" if b["status"] == bil.PARTIALLY_PAID else "") for b in open_bills}
        if st.session_state.get("bill_pick") not in labels:
            st.session_state["bill_pick"] = open_bills[0]["bill_no"]
        pick = st.selectbox("Work on bill", list(labels), format_func=labels.get, key="bill_pick")
        bill_panel(bil.get_bill(db, pick), day_open)
    else:
        st.caption("No open bills.")

    done = [b for b in bil.list_bills(db, branch_id=branch_id, business_date=now.date().isoformat(), limit=200)
            if b["status"] in (bil.PAID, bil.VOID)]
    if done:
        st.subheader("Paid and void today")
        st.dataframe([{"Bill": b["bill_no"], "Customer": b["customer"], "Total (PKR)": b["total"], "Tips": b["tips"],
                       "Paid with": ", ".join(sorted({bil.METHODS[p["method"]] for p in b["payments"]})),
                       "Status": b["status"]} for b in done], hide_index=True)


# ---------------------------------------------------------------- day close
def day_start(branch_id: str) -> None:
    ss = st.session_state
    try:
        d = dys.start_day(ss.db, branch=branch_id, opening_float=ss.get("day_float", 0), by=_staff())
        flash("success", f"Day {d['day_no']} started with PKR {d['opening_float']:,} in the drawer.")
    except dys.DayError as exc:
        flash("error", str(exc))


def day_move(branch_id: str) -> None:
    ss = st.session_state
    reason = ss.get("mv_reason")
    try:
        dys.add_cash_move(ss.db, branch_id=branch_id, kind=ss.get("mv_kind", "IN"), amount=ss.get("mv_amount"),
                          reason=reason, approved_by=ss.get("mv_approver"), manager_code=ss.get("mv_code"), by=_staff())
        flash("success", f"Cash {ss.get('mv_kind', 'IN').lower()} recorded.")
        for key in ("mv_amount", "mv_reason"):
            ss.pop(key, None)
    except dys.DayError as exc:
        flash("error", str(exc))


def day_count(day_no: str) -> None:
    st.session_state[f"counted_{day_no}"] = float(st.session_state.get(f"count_input_{day_no}") or 0)


def day_close(branch_id: str, day_no: str) -> None:
    ss = st.session_state
    try:
        d = dys.close_day(ss.db, branch_id=branch_id, counted_cash=ss[f"counted_{day_no}"],
                          float_left=ss.get(f"float_left_{day_no}"), note=ss.get(f"close_note_{day_no}"), by=_staff())
        flash("success", f"Day {d['day_no']} closed. Over/short: PKR {d['over_short']:,}. To bank: PKR {d['to_bank']:,}.")
    except dys.DayError as exc:
        flash("error", str(exc))


def view_day(db, branch_id, now) -> None:
    day = dys.current_day(db, branch_id)
    if day is None:
        st.info("The day has not been started. Count the cash in the drawer and start the day; payments need an open day.")
        st.number_input("Opening cash in the drawer (PKR)", min_value=0.0, value=float(config.DEFAULT_FLOAT_PKR), step=500.0,
                        key="day_float")
        st.button("Start Day", key="day_start", on_click=day_start, args=(branch_id,), type="primary")
    else:
        no = day["day_no"]
        st.markdown(f"**{no}** · opened {day['opened_at'][11:16]} on {day['business_date']} by {day['opened_by']} · "
                    f"opening cash PKR {day['opening_float']:,}")
        totals = dys.day_totals(db, day)
        a, b, c, d, e = st.columns(5)
        a.metric("Net sales", f"{totals['net_sales']:,}")
        b.metric("Cash", f"{totals['sales_by_method']['cash']:,}")
        c.metric("Card", f"{totals['sales_by_method']['card']:,}")
        d.metric("Online", f"{totals['sales_by_method']['online']:,}")
        e.metric("Tips", f"{totals['tips']:,}")
        st.caption(f"Bills paid {totals['bills_paid']} · discounts PKR {totals['discounts']:,} · voids {totals['bills_voided']} · "
                   f"refunds PKR {sum(totals['refunds_by_method'].values()):,}"
                   + (f" (+ tips refunded {totals['tips_refunded']:,})" if totals["tips_refunded"] else ""))
        waiting = dys.open_bills(db, branch_id)
        if waiting["partly_paid"]:
            st.error("Partly paid bills (finish or void them before closing): " + ", ".join(waiting["partly_paid"]))
        if waiting["unpaid"]:
            st.warning("Unpaid bills: " + ", ".join(waiting["unpaid"]))

        with st.expander("Cash in / cash out"):
            moves = dys.cash_moves(db, no)
            if moves:
                st.dataframe([{"Time": m["at"][11:16], "In/Out": m["kind"], "PKR": m["amount"], "Reason": m["reason"],
                               "By": m["by"], "Approved by": m.get("approved_by") or ""} for m in moves], hide_index=True)
            x, y = st.columns(2)
            kind = x.radio("Cash", ["IN", "OUT"], key="mv_kind", horizontal=True,
                           format_func=lambda k: "Put in" if k == "IN" else "Take out")
            y.number_input("Amount (PKR)", min_value=0.0, step=100.0, key="mv_amount")
            st.text_input("Reason", key="mv_reason", placeholder="e.g. more change from the bank / paid the ice supplier")
            if kind == "OUT":
                approval_fields("mv")
            st.button("Record", key="mv_go", on_click=day_move, args=(branch_id,))

        st.subheader("Close Day")
        counted = st.session_state.get(f"counted_{no}")
        if counted is None:
            st.caption("Blind count: count all the cash in the drawer (opening cash included) and enter it. "
                       "The expected amount is shown only after you enter your count.")
            st.number_input("Cash counted (PKR)", min_value=0.0, step=100.0, key=f"count_input_{no}")
            st.button("Enter count", key=f"count_go_{no}", on_click=day_count, args=(no,), type="primary")
        else:
            expected = totals["expected_cash"]
            diff = out(money(counted) - money(expected))
            p, q, r = st.columns(3)
            p.metric("Counted", f"{out(counted):,}")
            q.metric("Expected", f"{expected:,}")
            r.metric("Over / short", f"{diff:,}", delta=None if diff == 0 else ("over" if diff > 0 else "short"),
                     delta_color="off")
            st.caption("Expected = opening cash + cash sales + cash tips − cash refunds + cash in − cash out. "
                       "The count is locked once entered.")
            st.number_input("Cash to leave in the drawer for the next day (PKR)", min_value=0.0, max_value=float(counted),
                            value=float(min(counted, day["opening_float"])), step=500.0, key=f"float_left_{no}")
            st.text_input("Note" + (" (required: the drawer is over/short)" if abs(diff) > config.CASH_TOLERANCE_PKR else ""),
                          key=f"close_note_{no}")
            st.button("Close Day", key=f"close_go_{no}", on_click=day_close, args=(branch_id, no), type="primary")

    history = [d for d in dys.list_days(db, branch_id, limit=10) if d["status"] == dys.CLOSED]
    if history:
        st.subheader("Past days")
        st.dataframe([{"Day": d["day_no"], "Date": d["business_date"], "Closed": (d.get("closed_at") or "")[:16].replace("T", " "),
                       "Net sales": d["totals"]["net_sales"], "Tips": d["totals"]["tips"], "Expected cash": d["expected_cash"],
                       "Counted": d["counted_cash"], "Over/short": d["over_short"], "To bank": d["to_bank"],
                       "Note": d.get("note") or ""} for d in history], hide_index=True)


def render(db, branch_id, view) -> None:
    now = now_pkt()
    for kind, text in st.session_state.pop("flashes", []):
        getattr(st, kind)(text)
    counts = Counter(o["status"] for o in svc.list_orders(db, branch_id=branch_id, statuses=svc.OPEN_STATUSES, limit=500))
    st.caption(f"New {counts[svc.PENDING]} · Cooking {counts[svc.CONFIRMED]} · Ready {counts[svc.READY]} · "
               f"Out for delivery {counts[svc.OUT_FOR_DELIVERY]} · updated {now:%H:%M:%S}")
    {"New orders": view_new, "Kitchen": view_kitchen, "Pickup & delivery": view_handover, "Floor": view_floor,
     "Reservations": view_reservations, "Bills": view_bills, "Day Close": view_day, "Today": view_today}[view](db, branch_id, now)


# ---------------------------------------------------------------- page
require_access()
db = connect()
branches = list(db["branches"].find({}, {"branch_name": 1}).sort("_id"))
with st.sidebar:
    st.header("🧑‍🍳 Staff")
    names = {b["branch_name"]: b["_id"] for b in branches}
    branch_name = st.selectbox("Branch", list(names), key="branch")
    st.text_input("Your name (shown in the order history)", key="staff_name", value=st.session_state.get("staff_name", "staff"))
    view = st.radio("Screen", VIEWS, key="view")
    auto = st.toggle("Refresh automatically", value=REFRESH_SECONDS > 0, disabled=REFRESH_SECONDS <= 0, key="auto")
    if not config.STAFF_ACCESS_CODE:
        st.warning("No STAFF_ACCESS_CODE is set. Fine on your own PC; set one before putting this app online.")
    open_day = dys.current_day(db, names[branch_name])
    st.caption(f"💰 Day open since {open_day['opened_at'][11:16]} ({open_day['day_no']})" if open_day
               else "💰 Day not started: payments are blocked until Start Day.")
    st.caption("New chat orders wait here for **Accept**." if not config.ORDER_AUTO_ACCEPT else
               "ORDER_AUTO_ACCEPT is on: chat orders go straight to the kitchen.")

st.title(f"{view} · {branch_name}")
if auto and REFRESH_SECONDS > 0:
    st.fragment(run_every=f"{REFRESH_SECONDS}s")(render)(db, names[branch_name], view)
else:
    render(db, names[branch_name], view)
