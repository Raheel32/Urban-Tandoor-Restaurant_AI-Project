"""
FOODPANDA orders (docs/FOODPANDA.md). Staff copy the order from the Foodpanda tablet into New order, with its number.

    typed in ──► kitchen ──► ready ──► Foodpanda's rider takes it (Completed) ──► bill made and settled as "Foodpanda"

* The guest paid Foodpanda (or pays its rider), and Foodpanda pays the restaurant later. So this money is a sale, but never
  in the cash drawer, and it is shown apart in Day close and the reports.
* The amounts are the prices of OUR menu, before Foodpanda's commission. What arrives in the bank is less.
* There is no connection to Foodpanda's computers: nothing arrives or is accepted there by itself.
"""
import logging
import re

from chatbot.clock import now_pkt

log = logging.getLogger(__name__)
ID, LABEL = "foodpanda", "Foodpanda"


def clean_ref(text) -> str | None:
    ref = re.sub(r"[\s#]+", "", str(text or "")).upper()
    return ref if re.fullmatch(r"[A-Z0-9-]{3,24}", ref) else None


def is_order(order: dict) -> bool:
    return (order.get("partner") or {}).get("id") == ID


def same_order(db, branch_id: str, ref: str, date: str) -> dict | None:
    """The order with this Foodpanda number that was already typed in today."""
    return db["orders"].find_one({"branch_id": branch_id, "partner.ref": ref, "business_date": date,
                                  "status": {"$nin": ["CANCELLED", "REJECTED"]}})


def settle(db, order_no: str, *, by: str, now_fn=now_pkt) -> bool:
    """The food left with Foodpanda's rider: make the bill and settle it. When that is not possible (the day is closed), the
    order stays under Bills > "Not paid yet" and staff finish it there."""
    from . import bills
    try:
        bill = bills.bill_for_order(db, order_no) or bills.create_bill(db, order_nos=[order_no], by=by, now_fn=now_fn)
        if bill["status"] in bills.OPEN_BILL_STATUSES:
            order = db["orders"].find_one({"_id": order_no})
            bills.record_payment(db, bill["bill_no"], method=ID, reference=order["partner"]["ref"], by=by, now_fn=now_fn)
        return True
    except Exception:
        log.exception("Foodpanda order %s was not settled", order_no)
        return False
