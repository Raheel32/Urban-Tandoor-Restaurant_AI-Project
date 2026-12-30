"""
ACTIVITY LOG - who did what, when. One small document per action in `activity_log`:

    {"at": "2026-12-10T20:15:03+05:00", "action": "bill.void", "by": "Sana Khan", "branch_id": "UTG-KHI-001",
     "ref": "BILL-2026-00012", "detail": "Wrong order billed (approved by Asif Ali)"}

The services (orders, reservations, bills, days, staff) write it right after a change succeeds, so the log is the same
whether the change came from the staff app, the API or the chatbot. Writing the log must never break the real action:
if it fails we only note it in the server log.

Logs are append-only from the app's point of view: there is no screen or endpoint that edits or deletes them.
"""
import logging
import re
from datetime import datetime

from chatbot.clock import now_pkt
from .common import clean

ACTIVITY = "activity_log"

ACTION_TEXT = {
    "order.placed": "Order placed", "order.status": "Order status changed",
    "reservation.booked": "Table booked", "reservation.walk_in": "Walk-in seated", "reservation.status": "Booking status changed",
    "reservation.unblocked": "Number may book online again",
    "table.updated": "Table changed", "table.added": "Table added", "table.new_pin": "New table PIN",
    "table.pin_blocked": "Too many wrong table PINs", "table.request_done": "Table request done", "branch.address": "Branch address changed",
    "menu.price": "Price changed", "menu.size": "Dish size changed", "menu.on": "Dish switched on", "menu.off": "Dish switched off",
    "bill.created": "Bill made", "bill.discount": "Discount", "bill.points": "Points on a bill", "loyalty.linked": "Customer added to a bill (points)",
    "loyalty.settings": "Loyalty points settings", "bill.payment": "Payment taken", "bill.void": "Bill voided",
    "day.started": "Day started", "day.cash_move": "Cash in/out", "day.closed": "Day closed",
    "staff.login": "Logged in", "staff.logout": "Logged out", "staff.login_failed": "Login failed",
    "staff.approval_failed": "Approval PIN wrong", "staff.user_created": "Staff added", "staff.user_changed": "Staff changed",
    "staff.pin_reset": "PIN reset", "staff.pin_changed": "PIN changed", "staff.role_changed": "Role permissions changed",
    "inventory.received": "Delivery received", "inventory.wastage": "Wastage", "inventory.adjusted": "Stock corrected",
    "inventory.count_started": "Stock count started", "inventory.count_finished": "Stock count approved",
    "inventory.count_cancelled": "Stock count cancelled", "po.created": "Purchase order made",
    "po.approved": "Purchase order approved", "po.sent": "Purchase order sent", "po.received": "Purchase order delivery",
    "po.closed": "Purchase order closed", "po.cancelled": "Purchase order cancelled",
    "assistant.asked": "Asked the AI assistant", "assistant.helpful": "AI answer: helpful",
    "assistant.not_helpful": "AI answer: not helpful",
    "chat.limited": "Chat message limit reached", "order.limited": "Chat order refused (limit)",
    "reservation.limited": "Chat booking refused (limit)", "order.transfer": "Online transfer received",
    "charge.settings": "Extra charges list changed", "bill.charge": "Extra charge on a bill",
    "attendance.in": "Checked in", "attendance.out": "Checked out", "attendance.corrected": "Attendance corrected",
    "supplier.entry": "Supplier payment written down", "supplier.cancelled": "Supplier payment cancelled", "supplier.days": "Days to pay changed",
    "supplier.assigned": "Delivery given to a supplier", "schedule.changed": "Schedule changed", "schedule.shifts": "Shifts changed",
    "schedule.copied": "Schedule copied", "gift.sold": "Gift card sold", "gift.new_code": "Gift card: new code", "gift.cancelled": "Gift card cancelled",
    "expense.added": "Expense written down", "expense.cancelled": "Expense cancelled", "salary.set": "Pay changed", "salary.entry": "Advance, bonus or deduction",
    "salary.paid": "Salary paid", "salary.cancelled": "Salary payment cancelled", "promo.saved": "Promo code saved", "tax.settings": "Tax invoice settings changed",
    "tax.test": "Tax test sent",
    "room.settings": "Room prices changed", "menu.added": "Dish added", "menu.edited": "Dish changed", "menu.photo": "Dish photo changed",
    "menu.deleted": "Dish deleted", "bill.whatsapp": "Bill opened in WhatsApp",
    "banner.saved": "Banner saved", "banner.deleted": "Banner deleted", "menu.marks": "Dish labels changed",
    "customer.registered": "Customer account made", "customer.login_failed": "Customer login failed",
    "customer.pin_reset": "Customer PIN reset", "customer.deleted": "Customer account deleted",
    "customer.limited": "Customer login/sign-up refused (limit)",
}


def log(db, action: str, *, by=None, branch_id=None, ref=None, detail=None, now: datetime | None = None) -> None:
    try:
        db[ACTIVITY].insert_one({"at": (now or now_pkt()).isoformat(timespec="seconds"), "action": action,
                                 "by": clean(by, 60) or "system", "branch_id": branch_id, "ref": clean(ref, 60) or None,
                                 "detail": clean(detail, 300) or None})
    except Exception:                                  # never fail the real change because the log could not be written
        logging.getLogger(__name__).exception("Could not write activity %s %s", action, ref)


def search(db, *, branch_id=None, action=None, by=None, ref=None, date_from=None, date_to=None, limit: int = 200) -> list:
    """Newest first. date_from / date_to are YYYY-MM-DD (inclusive). `action` may be a prefix such as 'bill.'."""
    query: dict = {}
    if branch_id:
        query["branch_id"] = branch_id
    if action:
        query["action"] = {"$regex": f"^{_escape(action)}"}
    if by:
        query["by"] = {"$regex": _escape(by), "$options": "i"}
    if ref:
        query["ref"] = {"$regex": _escape(ref), "$options": "i"}
    if date_from or date_to:
        query["at"] = {}
        if date_from:
            query["at"]["$gte"] = str(date_from)
        if date_to:
            query["at"]["$lt"] = f"{date_to}T99"              # everything on that day ('T99' sorts after any time)
    rows = db[ACTIVITY].find(query).sort([("at", -1), ("_id", -1)]).limit(max(1, min(int(limit), 2000)))  # _id: same second
    return [{**{k: v for k, v in r.items() if k != "_id"}, "what": ACTION_TEXT.get(r["action"], r["action"])} for r in rows]


def _escape(text) -> str:
    return re.escape(str(text).strip()[:60])
