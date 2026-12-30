"""
EXTRA CHARGES on a bill: a birthday set-up, packing, a service charge (docs/BILLING.md).

Nothing is added by itself: the cashier decides for every bill. The restaurant makes a list of ready charges per branch once
(Store settings > Extra charges, permission "charges.manage"); the cashier taps the ones that fit, or types a one-time charge.

* kind "amount"  = so many PKR.   kind "percent" = a part of the food after discount and points; it follows the discount.
* Only before the first payment, like a discount: the guest must never pay a total that changes afterwards.
* A charge comes after the tax (no tax on the charge itself) and is in the activity log with who added it.

    billing_settings   {_id: branch_id, charges: [{id, label, kind, value}], updated_at, updated_by}
    bills.charges      [{id, label, kind, value, by, at}]      the amount is worked out in app/bills.py amounts()
"""
import secrets

from chatbot.clock import now_pkt
from . import activity, staff
from .bills import PAID, UNPAID, BillError, _load, _save, _with_amounts
from .common import clean, iso
from .money import ApprovalError, money, out

SETTINGS = "billing_settings"
MAX_READY, MAX_ON_BILL, MAX_AMOUNT, MAX_PERCENT = 12, 8, 200_000, 25


class ChargeError(ValueError):
    pass


def _clean(row: dict) -> dict:
    label = clean(row.get("label"), 30)
    if not label or len(label) < 2:
        raise ChargeError("Give the charge a name, for example Birthday set-up. The guest reads it on the bill.")
    kind = "percent" if row.get("kind") == "percent" else "amount"
    value = money(row.get("value") or 0)
    if value <= 0:
        raise ChargeError(f"{label}: type an amount above 0.")
    if kind == "percent" and value > MAX_PERCENT:
        raise ChargeError(f"{label}: at most {MAX_PERCENT}%.")
    if kind == "amount" and value > MAX_AMOUNT:
        raise ChargeError(f"{label}: at most PKR {MAX_AMOUNT:,}.")
    return {"label": label, "kind": kind, "value": out(value)}


def text(charge: dict) -> str:
    return f"{charge['label']} {charge['value']:g}%" if charge["kind"] == "percent" else f"{charge['label']} PKR {charge['value']:,}"


# ---------------------------------------------------------------- the ready list
def get(db, branch_id: str) -> dict:
    doc = db[SETTINGS].find_one({"_id": branch_id}) or {}
    return {"charges": doc.get("charges") or [], "updated_at": doc.get("updated_at"), "updated_by": doc.get("updated_by")}


def save(db, branch_id: str, rows: list, *, by: str, now_fn=now_pkt) -> dict:
    if len(rows or []) > MAX_READY:
        raise ChargeError(f"At most {MAX_READY} ready charges.")
    known = {c["id"] for c in get(db, branch_id)["charges"]}
    new, names = [], set()
    for row in rows or []:
        c = _clean(row)
        if c["label"].lower() in names:
            raise ChargeError(f'Two charges are called "{c["label"]}".')
        names.add(c["label"].lower())
        new.append({"id": row["id"] if row.get("id") in known else secrets.token_hex(4), **c})
    now = now_fn()
    db[SETTINGS].update_one({"_id": branch_id}, {"$set": {"charges": new, "updated_at": iso(now), "updated_by": by}}, upsert=True)
    activity.log(db, "charge.settings", by=by, branch_id=branch_id, ref=branch_id, now=now,
                 detail="Ready charges: " + (", ".join(text(c) for c in new) or "none"))
    return get(db, branch_id)


# ---------------------------------------------------------------- on a bill
def _changeable(db, bill_no: str) -> dict:
    bill = _load(db, bill_no)
    if bill["status"] != UNPAID or bill.get("payments"):
        raise BillError("Charges can only be changed before the first payment." if bill["status"] != PAID
                        else "This bill is already paid.", 409)
    return bill


def add(db, bill_no: str, *, ready_id: str | None = None, label=None, value=None, by: str = "staff", now_fn=now_pkt) -> dict:
    """ready_id = one of the branch's ready charges; else a one-time charge with its own name and PKR amount."""
    bill, now = _changeable(db, bill_no), now_fn()
    have = bill.get("charges") or []
    if ready_id:
        c = next((x for x in get(db, bill["branch_id"])["charges"] if x["id"] == ready_id), None)
        if c is None:
            raise BillError("This charge is no longer in the list. Refresh.", 404)
        if any(x["id"] == ready_id for x in have):
            raise BillError(f"{c['label']} is already on this bill.", 409)
    else:
        c = {"id": secrets.token_hex(4), **_clean({"label": label, "value": value})}
    if len(have) >= MAX_ON_BILL:
        raise BillError(f"At most {MAX_ON_BILL} charges on one bill.")
    who = clean(by, 60) or "staff"
    row = {**{k: c[k] for k in ("id", "label", "kind", "value")}, "by": who, "at": iso(now)}
    saved = _save(db, bill, {"charges": have + [row]},
                  {"status": UNPAID, "at": iso(now), "by": who, "note": f"charge added: {text(c)}"}, now)
    activity.log(db, "bill.charge", by=who, branch_id=bill["branch_id"], ref=bill["_id"], now=now,
                 detail=f"added {text(c)}" + ("" if ready_id else " (one-time)"))
    return _with_amounts(saved)


def is_room(charge_id) -> bool:
    return str(charge_id or "").startswith("room-")


def remove(db, bill_no: str, charge_id: str, *, approved_by=None, by: str = "staff", now_fn=now_pkt) -> dict:
    """A room's price came by itself (app/rooms.py), so taking it off is like a discount: somebody must approve it."""
    bill, now = _changeable(db, bill_no), now_fn()
    have = bill.get("charges") or []
    c = next((x for x in have if x["id"] == charge_id), None)
    if c is None:
        raise BillError("This charge is not on the bill any more.", 404)
    who = clean(by, 60) or "staff"
    extra = ""
    if is_room(charge_id):
        try:
            extra = f", approved by {staff.approver_name(db, approved_by, None, 'discounts.approve')}"
        except ApprovalError as exc:
            raise BillError(str(exc), 403)
    saved = _save(db, bill, {"charges": [x for x in have if x["id"] != charge_id]},
                  {"status": UNPAID, "at": iso(now), "by": who, "note": f"charge removed: {text(c)}"}, now)
    activity.log(db, "bill.charge", by=who, branch_id=bill["branch_id"], ref=bill["_id"], now=now, detail=f"removed {text(c)}{extra}")
    return _with_amounts(saved)
