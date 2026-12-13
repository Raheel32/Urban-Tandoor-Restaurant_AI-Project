"""Part C: the staff app's live upgrades - sound alerts for new orders / bookings (app/live.py) and the kitchen tablet."""
import io
import wave
from datetime import timedelta

from app import config, live
from app import orders as svc
from app import reservations as rsv
from chatbot.clock import now_pkt
from tests.staffkit import open_staff_app

PECHS = "UTG-KHI-001"


def place(db, **changes):
    details = dict(branch="PECHS", order_type="pickup", customer_name="Ali Khan", phone="0300 1234567",
                   items=[{"menu_id": "MENU001", "quantity": 2}], source="chat")
    details.update(changes)
    return svc.create_order(db, **details)


# ------------------------------------------------------------------ the sounds
def test_the_sounds_are_real_wav_files():
    for kind in ("order", "booking"):
        with wave.open(io.BytesIO(live.sound(kind))) as w:
            assert w.getframerate() == live.RATE and w.getnframes() > live.RATE * 0.5
    a, b = live.fresh_sound("order", 1), live.fresh_sound("order", 2)
    assert a != b                                                   # each alert is a "new" file, so it plays again
    with wave.open(io.BytesIO(b)) as w:
        assert w.getnframes() == wave.open(io.BytesIO(live.sound("order"))).getnframes() + 2


# ------------------------------------------------------------------ what is new
def test_first_look_only_remembers_then_new_orders_ring(db):
    place(db)
    memory = live.new_memory(PECHS)
    assert live.check(db, memory, watch="accept", bookings=False) == []          # old orders: no ten rings at login
    assert live.check(db, memory, watch="accept", bookings=False) == []
    new = place(db, phone="0301 1234568")
    events = live.check(db, memory, watch="accept", bookings=False)
    assert len(events) == 1 and events[0]["kind"] == "order" and new["order_no"] in events[0]["text"]
    assert events[0]["sound"] == "order" and memory["rings"] == 1
    assert live.check(db, memory, watch="accept", bookings=False) == []          # announced once


def test_the_kitchen_hears_accepted_orders(db):
    memory = live.new_memory(PECHS)
    live.check(db, memory, watch="kitchen", bookings=False)
    order = place(db)
    assert live.check(db, memory, watch="kitchen", bookings=False) == []          # still waiting for Accept
    svc.change_status(db, order["order_no"], svc.CONFIRMED, by="Sana", phone_confirmed=True)
    events = live.check(db, memory, watch="kitchen", bookings=False)
    assert events[0]["kind"] == "kitchen" and "New in the kitchen" in events[0]["text"]


def test_a_waiting_order_rings_again(db, monkeypatch):
    monkeypatch.setattr(config, "STAFF_ALERT_REPEAT_SECONDS", 120)
    clock = [1000.0]
    memory = live.new_memory(PECHS)
    live.check(db, memory, watch="accept", bookings=False, clock=lambda: clock[0])
    order = place(db)
    assert live.check(db, memory, watch="accept", bookings=False, clock=lambda: clock[0])[0]["kind"] == "order"
    later = lambda: now_pkt() + timedelta(minutes=3)                              # noqa: E731
    clock[0] += 60
    assert live.check(db, memory, watch="accept", bookings=False, now_fn=later, clock=lambda: clock[0]) == []
    clock[0] += 61
    again = live.check(db, memory, watch="accept", bookings=False, now_fn=later, clock=lambda: clock[0])
    assert again[0]["kind"] == "waiting" and order["order_no"] in again[0]["text"] and "3 min" in again[0]["text"]
    svc.change_status(db, order["order_no"], svc.CONFIRMED, by="Sana", phone_confirmed=True)
    clock[0] += 500
    assert live.check(db, memory, watch="accept", bookings=False, now_fn=later, clock=lambda: clock[0]) == []
    monkeypatch.setattr(config, "STAFF_ALERT_REPEAT_SECONDS", 0)                  # 0 = ring only once


def test_customer_bookings_ring_softly_staff_bookings_do_not(db):
    memory = live.new_memory(PECHS, now_pkt() - timedelta(seconds=5))
    live.check(db, memory, watch="", bookings=True)
    day = (now_pkt() + timedelta(days=2)).date().isoformat()
    guest = dict(branch="PECHS", date=day, time="19:00", party_size=4, guest_name="Sara", phone="0300 7654321")
    rsv.create_reservation(db, source="staff", staff=True, **guest)
    assert live.check(db, memory, watch="", bookings=True) == []
    made = rsv.create_reservation(db, source="chat", **{**guest, "time": "20:00", "phone": "0300 7654322"})
    events = live.check(db, memory, watch="", bookings=True)
    assert events == [{"kind": "booking", "sound": "booking",
                       "text": f"📅 New booking: {made['reservation_no']} · 4 guests · {day} 20:00"}]


# ------------------------------------------------------------------ in the staff app
def _audio(at):
    return [e for e in at.get("audio")]


def test_staff_app_rings_and_shows_a_pop_up(monkeypatch, db):
    at = open_staff_app(monkeypatch, db, username="asif", name="Asif Ali", role="manager")
    assert not at.exception and at.toggle(key="alert_sound").value is True
    assert _audio(at) == []
    order = place(db)
    at.run()
    assert len(_audio(at)) == 1
    assert any(order["order_no"] in t.value for t in at.toast)
    assert "Last alert" in " ".join(c.value for c in at.sidebar.caption)
    at.run()
    assert _audio(at) == []                                          # rang once
    at.toggle(key="alert_sound").set_value(False).run()
    place(db, phone="0301 2223334")
    at.run()
    assert _audio(at) == [] and len(at.toast) >= 1                   # muted: still the pop-up
    at.button(key="alert_test").click().run()
    assert len(_audio(at)) == 1                                       # "Test sound" always plays


def test_kitchen_tablet_screen(monkeypatch, db):
    first = place(db)
    svc.change_status(db, first["order_no"], svc.CONFIRMED, by="Sana", phone_confirmed=True)
    second = place(db, phone="0301 1112223", items=[{"menu_id": "MENU002", "quantity": 1}], note="kam mirch")
    svc.change_status(db, second["order_no"], svc.CONFIRMED, by="Sana", phone_confirmed=True)
    db.orders.update_one({"_id": first["order_no"]},                 # cooking for 40 min: late
                         {"$set": {"status_history.1.at": (now_pkt() - timedelta(minutes=40)).isoformat()}})
    at = open_staff_app(monkeypatch, db, username="kamran", name="Kamran", role="kitchen", login=False)
    from tests.staffkit import make_user
    make_user(db, "kamran", "Kamran", "kitchen")
    at.query_params["screen"] = "kitchen"
    at.session_state["staff_user"] = "kamran"
    at.session_state["last_active"] = __import__("time").time()
    at.run()
    assert not at.exception
    assert at.session_state["view"] == "Kitchen display"            # ?screen=kitchen opens the tablet screen
    text = " ".join(m.value for m in at.markdown)
    assert "Cooking **2**" in text and "Still to make" in text and f"#{first['order_no'][-4:]}" in text
    assert any("Late by" in e.value for e in at.error) and any("kam mirch" in w.value for w in at.warning)
    assert "#B42318" in text                                          # the late order's tile is red
    ready = [b for b in at.button if b.label == "✅ Ready"]
    assert len(ready) == 2
    ready[0].click().run()
    assert svc.get_order(db, first["order_no"])["status"] == svc.READY     # oldest first
    assert any(b.label == "↩ Undo" for b in at.button)
    assert at.toggle(key="alert_sound")                              # sound controls are on the page (no sidebar)


def test_the_kitchen_tablet_is_not_logged_out_after_a_quiet_half_hour(monkeypatch, db):
    import time as clock
    from tests.staffkit import make_user
    make_user(db, "kamran", "Kamran", "kitchen")
    for tablet, still_in in ((True, True), (False, False)):
        at = open_staff_app(monkeypatch, db, login=False)
        if tablet:
            at.query_params["screen"] = "kitchen"
        at.session_state["staff_user"] = "kamran"
        at.session_state["last_active"] = clock.time() - 40 * 60          # 40 minutes without a tap
        at.run()
        logged_in = not any("Logged out after" in str(e.value) for e in list(at.error) + list(at.info) + list(at.warning))
        assert logged_in is still_in and (("Kitchen display" in [t.value for t in at.title] or tablet) or not still_in)
