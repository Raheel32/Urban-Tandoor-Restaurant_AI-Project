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
from app import reservations as rsv                     # noqa: E402
from app.indexes import ensure_service_setup            # noqa: E402
from chatbot import health                              # noqa: E402
from chatbot.catalog import Catalog                     # noqa: E402
from chatbot.clock import now_pkt                       # noqa: E402

REFRESH_SECONDS = int(os.getenv("STAFF_REFRESH_SECONDS", "10"))     # 0 = no automatic refresh
REJECT_REASONS = ["Item not available", "Kitchen too busy", "Could not reach the customer", "Outside delivery area",
                  "Duplicate order", "Other"]
VIEWS = ["New orders", "Kitchen", "Pickup & delivery", "Floor", "Reservations", "Today"]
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


def render(db, branch_id, view) -> None:
    now = now_pkt()
    for kind, text in st.session_state.pop("flashes", []):
        getattr(st, kind)(text)
    counts = Counter(o["status"] for o in svc.list_orders(db, branch_id=branch_id, statuses=svc.OPEN_STATUSES, limit=500))
    st.caption(f"New {counts[svc.PENDING]} · Cooking {counts[svc.CONFIRMED]} · Ready {counts[svc.READY]} · "
               f"Out for delivery {counts[svc.OUT_FOR_DELIVERY]} · updated {now:%H:%M:%S}")
    {"New orders": view_new, "Kitchen": view_kitchen, "Pickup & delivery": view_handover, "Floor": view_floor,
     "Reservations": view_reservations, "Today": view_today}[view](db, branch_id, now)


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
    st.caption("New chat orders wait here for **Accept**." if not config.ORDER_AUTO_ACCEPT else
               "ORDER_AUTO_ACCEPT is on: chat orders go straight to the kitchen.")

st.title(f"{view} · {branch_name}")
if auto and REFRESH_SECONDS > 0:
    st.fragment(run_every=f"{REFRESH_SECONDS}s")(render)(db, names[branch_name], view)
else:
    render(db, names[branch_name], view)
