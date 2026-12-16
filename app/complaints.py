"""
COMPLAINTS - a customer reports a problem with an order; staff follow it until it is resolved; a manager may give a
discount on the customer's NEXT order (a "complaint credit").

    customer (app / chat) ──► complaint CMP-2026-000042  open ──► in progress ──► resolved (+ note, + credit?)
                                                                                     │
    next bill for that phone number ◄── "Apply complaint credit Rs 300" (Bills screen) ┘

* A complaint belongs to one order the customer really placed (their own chat, or their account) and can be made up to
  COMPLAINT_DAYS after it. One open complaint per order.
* The assistant only COLLECTS the details. It never promises money: a credit is decided by a person with the
  "discounts.approve" permission (a manager), on the Complaints screen.
* A credit is kept in customer_credits for the customer's phone number. Staff apply it to that customer's next bill (it
  becomes the bill's discount, reason "Complaint CMP-..."). It can be used once and expires after COMPLAINT_CREDIT_DAYS.

See docs/COMPLAINTS.md.
"""
import logging
from datetime import datetime, timedelta

from chatbot.clock import now_pkt
from . import activity
from . import config
from .common import clean, iso
from .money import ApprovalError, money, out
from .numbering import insert_numbered

log = logging.getLogger(__name__)

COMPLAINTS, CREDITS = "complaints", "customer_credits"
OPEN, IN_PROGRESS, RESOLVED = "open", "in_progress", "resolved"
STATUS_LABELS = {OPEN: "Received", IN_PROGRESS: "Being looked at", RESOLVED: "Resolved"}
KINDS = {"late": "Late delivery / long wait", "wrong_item": "Wrong item", "missing_item": "Something missing",
         "quality": "Food quality", "rider": "Rider / staff behaviour", "other": "Something else"}


class ComplaintError(Exception):
    def __init__(self, message: str, status: int = 422):
        super().__init__(message)
        self.status = status


def _when(text) -> datetime | None:
    try:
        return datetime.fromisoformat(text) if text else None
    except (TypeError, ValueError):
        return None


# ------------------------------------------------------------------ the customer reports a problem
def create(db, *, order: dict, kind: str, text, source: str = "app", now_fn=now_pkt) -> dict:
    """`order` must already be checked as the customer's own (chatbot/webchat.py, chatbot/tools.py)."""
    if kind not in KINDS:
        raise ComplaintError(f"Choose what went wrong: {', '.join(KINDS.values())}.")
    words = clean(text, 500)
    if len(words) < 5:
        raise ComplaintError("Please write a few words about what went wrong.")
    now = now_fn()
    placed = _when(order.get("created_at"))
    if placed and now - placed > timedelta(days=config.COMPLAINT_DAYS):
        raise ComplaintError(f"Complaints can be made up to {config.COMPLAINT_DAYS} days after the order. Please call "
                             f"{config.RESTAURANT_PHONE or 'the restaurant'}.")
    if db[COMPLAINTS].find_one({"order_no": order["order_no"], "status": {"$ne": RESOLVED}}, {"_id": 1}):
        raise ComplaintError("There is already an open complaint for this order. Staff will get back to you.", 409)
    doc = {"order_no": order["order_no"], "branch_id": order["branch_id"], "kind": kind, "text": words,
           "customer": {"name": (order.get("customer") or {}).get("name"),
                        "phone": (order.get("customer") or {}).get("phone")},
           "status": OPEN, "source": source, "created_at": iso(now), "updated_at": iso(now), "notes": [],
           "resolution": None}
    saved = insert_numbered(db, COMPLAINTS, doc, counter="complaints", prefix="CMP", year=now.year,
                            number_field="complaint_no", error_cls=ComplaintError)
    activity.log(db, "complaint.received", by="customer", branch_id=order["branch_id"], ref=saved["complaint_no"],
                 now=now, detail=f"{order['order_no']} · {KINDS[kind]}: {words[:80]}")
    return saved


def for_order(db, order_no: str) -> dict | None:
    """The newest complaint about this order."""
    return next(iter(db[COMPLAINTS].find({"order_no": order_no}).sort("created_at", -1).limit(1)), None)


def customer_view(c: dict | None) -> dict | None:
    """What the customer sees: no staff names or internal notes."""
    if not c:
        return None
    res = c.get("resolution") or {}
    return {"complaint_no": c["complaint_no"], "kind": KINDS.get(c["kind"], c["kind"]), "status": c["status"],
            "status_label": STATUS_LABELS[c["status"]], "text": c["text"], "created_at": c["created_at"],
            "answer": res.get("message"), "credit_pkr": res.get("credit_pkr") or 0,
            "credit_until": res.get("credit_until")}


# ------------------------------------------------------------------ staff
def get(db, complaint_no: str) -> dict:
    c = db[COMPLAINTS].find_one({"_id": str(complaint_no or "").strip().upper()})
    if c is None:
        raise ComplaintError(f"Complaint {complaint_no} was not found.", 404)
    return c


def list_complaints(db, *, branch_id: str | None = None, statuses=None, limit: int = 200) -> list:
    query: dict = {}
    if branch_id:
        query["branch_id"] = branch_id
    if statuses:
        query["status"] = {"$in": list(statuses)}
    found = list(db[COMPLAINTS].find(query).sort("created_at", 1).limit(limit))
    found.sort(key=lambda c: (c["status"] == RESOLVED, c["created_at"] if c["status"] != RESOLVED else ""))
    return found


def add_note(db, complaint_no: str, text, *, by: str, now_fn=now_pkt) -> dict:
    c = get(db, complaint_no)
    words = clean(text, 500)
    if not words:
        raise ComplaintError("Write the note first.")
    now = now_fn()
    changes = {"updated_at": iso(now)}
    if c["status"] == OPEN:
        changes["status"] = IN_PROGRESS
    db[COMPLAINTS].update_one({"_id": c["_id"]}, {"$set": changes,
                                                 "$push": {"notes": {"at": iso(now), "by": clean(by, 60), "text": words}}})
    activity.log(db, "complaint.note", by=by, branch_id=c["branch_id"], ref=c["_id"], now=now, detail=words[:100])
    return get(db, complaint_no)


def resolve(db, complaint_no: str, *, message, credit_pkr=0, approver=None, by: str, now_fn=now_pkt) -> dict:
    """Close the complaint with a message the customer sees. credit_pkr > 0 = a discount on their next order, which needs
    `approver` (an Approval for "discounts.approve", see app/staff.py)."""
    from . import staff as staff_service
    c = get(db, complaint_no)
    if c["status"] == RESOLVED:
        raise ComplaintError("This complaint is already resolved.", 409)
    words = clean(message, 400)
    if len(words) < 5:
        raise ComplaintError("Write what was done (the customer sees it).")
    try:
        credit = money(credit_pkr or 0)
    except ValueError as exc:
        raise ComplaintError(str(exc))
    if credit < 0 or credit > money(config.COMPLAINT_MAX_CREDIT_PKR):
        raise ComplaintError(f"The credit must be between 0 and PKR {config.COMPLAINT_MAX_CREDIT_PKR:,.0f}.")
    now = now_fn()
    resolution = {"message": words, "by": clean(by, 60), "at": iso(now), "credit_pkr": out(credit) if credit else 0}
    if credit:
        if not (c.get("customer") or {}).get("phone"):
            raise ComplaintError("This order has no phone number, so a credit cannot be kept for the next order.")
        try:
            approved = staff_service.approver_name(db, approver, None, "discounts.approve")
        except ApprovalError as exc:
            raise ComplaintError(str(exc), 403)
        until = (now + timedelta(days=config.COMPLAINT_CREDIT_DAYS)).date().isoformat()
        db[CREDITS].insert_one({"_id": c["_id"], "complaint_no": c["_id"], "phone": c["customer"]["phone"],
                                "amount_pkr": out(credit), "branch_id": c["branch_id"], "approved_by": approved,
                                "status": "open", "created_at": iso(now), "valid_until": until,
                                "used_bill_no": None, "used_at": None})
        resolution.update({"approved_by": approved, "credit_until": until})
    db[COMPLAINTS].update_one({"_id": c["_id"]}, {"$set": {"status": RESOLVED, "resolution": resolution,
                                                          "updated_at": iso(now)}})
    activity.log(db, "complaint.resolved", by=by, branch_id=c["branch_id"], ref=c["_id"], now=now,
                 detail=words[:80] + (f" · credit PKR {out(credit):,}" if credit else ""))
    return get(db, complaint_no)


# ------------------------------------------------------------------ complaint credits on the next bill
def open_credits(db, phone: str | None, now_fn=now_pkt) -> list:
    if not phone:
        return []
    today = now_fn().date().isoformat()
    return list(db[CREDITS].find({"phone": phone, "status": "open", "valid_until": {"$gte": today}}).sort("created_at", 1))


def credits_for_bill(db, bill: dict, now_fn=now_pkt) -> list:
    phones = {(o.get("customer") or {}).get("phone")
              for o in db["orders"].find({"_id": {"$in": bill.get("order_nos") or []}}, {"customer": 1})}
    return [c for p in phones if p for c in open_credits(db, p, now_fn)]


def apply_credit(db, bill_no: str, credit_id: str, *, by: str, now_fn=now_pkt) -> dict:
    """The credit becomes this bill's discount (already approved when the complaint was resolved). Used once."""
    from . import bills
    credit = db[CREDITS].find_one({"_id": credit_id})
    if credit is None or credit["status"] != "open":
        raise ComplaintError("This credit was already used or does not exist.", 409)
    bill = bills.get_bill(db, bill_no)
    if credit not in credits_for_bill(db, bill, now_fn):
        raise ComplaintError("This credit belongs to another customer, or it has expired.", 409)
    claimed = db[CREDITS].find_one_and_update({"_id": credit_id, "status": "open"},
                                              {"$set": {"status": "used", "used_bill_no": bill_no,
                                                        "used_at": iso(now_fn())}})
    if claimed is None:
        raise ComplaintError("This credit was just used on another bill.", 409)
    try:
        return bills.apply_credit_discount(db, bill_no, amount=credit["amount_pkr"],
                                           reason=f"Complaint {credit['complaint_no']}",
                                           approved_by=credit["approved_by"], by=by, now_fn=now_fn)
    except Exception:
        db[CREDITS].update_one({"_id": credit_id}, {"$set": {"status": "open", "used_bill_no": None, "used_at": None}})
        raise


# ------------------------------------------------------------------ the week in numbers
def counts(db, branch_id: str | None, since: str) -> dict:
    query: dict = {"created_at": {"$gte": since}}
    if branch_id:
        query["branch_id"] = branch_id
    out_: dict = {}
    for c in db[COMPLAINTS].find(query, {"kind": 1}):
        label = KINDS.get(c["kind"], c["kind"])
        out_[label] = out_.get(label, 0) + 1
    return dict(sorted(out_.items(), key=lambda kv: -kv[1]))
