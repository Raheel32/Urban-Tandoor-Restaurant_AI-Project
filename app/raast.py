"""
PAY BY RAAST: a QR code with the amount already in it. The guest scans it with their bank app (docs/RAAST.md).

    bill to pay ──► payload(IBAN, amount) ──► QR on the printed bill, the cashier's screen, the guest's phone, the rider's phone
    guest pays in the bank app ──► a person looks in the restaurant's bank app ──► records the payment on the bill

* The money goes straight to the restaurant's bank account (Raast person-to-person, by IBAN). No company in between, so nobody
  tells this app that the money arrived: a PERSON must check the bank app. A screenshot on the guest's phone is not proof.
* The account is set per branch by somebody with the permission "raast.manage" (only the admin at first): whoever can change
  the account can send the guests' money somewhere else. Every change is in the activity log, with the IBAN masked.
* The code follows the published Raast person-to-person layout: fields of <tag><length><value>, then a CRC-16 of everything.
      00 version "02" | 01 "11" without / "12" with an amount | 02 scheme "00" | 04 IBAN | 05 amount | 07 valid until | 10 CRC

    payment_settings   {_id: branch_id, raast: {on, iban, title}, updated_at, updated_by}
"""
import re
from datetime import timedelta

from chatbot.clock import now_pkt
from . import activity
from .common import clean, iso
from .money import money, out

SETTINGS = "payment_settings"
VALID_DAYS = 1                                    # how long a code with an amount says it is valid (some bank apps ignore it)


class RaastError(ValueError):
    pass


# ---------------------------------------------------------------- the account
def clean_iban(text) -> str:
    """'pk36 scbl 0000 0011 2345 6702' -> 'PK36SCBL0000001123456702'. Checks the length and the IBAN's own check digits, so a
    typing mistake is found here and not after the money is gone."""
    iban = re.sub(r"[\s-]+", "", str(text or "")).upper()
    if not re.fullmatch(r"PK\d{2}[A-Z]{4}[A-Z0-9]{16}", iban):
        raise RaastError("A Pakistani IBAN has 24 characters and starts with PK. Copy it from your bank app.")
    if int("".join(str(int(ch, 36)) for ch in iban[4:] + iban[:4])) % 97 != 1:
        raise RaastError("This IBAN has a typing mistake (its check digits do not match). Copy it from your bank app.")
    return iban


def mask(iban: str | None) -> str | None:
    return f"{iban[:4]} {iban[4:8]} •••• •••• {iban[-4:]}" if iban else None


def get(db, branch_id: str) -> dict:
    doc = db[SETTINGS].find_one({"_id": branch_id}) or {}
    r = doc.get("raast") or {}
    return {"on": bool(r.get("on") and r.get("iban")), "iban": r.get("iban"), "title": r.get("title") or "",
            "updated_at": doc.get("updated_at"), "updated_by": doc.get("updated_by")}


def save(db, branch_id: str, *, on: bool, iban=None, title=None, by: str, now_fn=now_pkt) -> dict:
    """iban=None or "" keeps the saved account (the form never shows the full number)."""
    old = get(db, branch_id)
    number = clean_iban(iban) if str(iban or "").strip() else old["iban"]
    name = clean(title, 60) or old["title"]
    if on and not number:
        raise RaastError("Type the IBAN of the restaurant's bank account first.")
    if on and len(name) < 3:
        raise RaastError("Type the account title, exactly as the bank app shows it. Guests compare it before they pay.")
    now = now_fn()
    db[SETTINGS].update_one({"_id": branch_id}, {"$set": {"raast": {"on": bool(on), "iban": number, "title": name},
                                                         "updated_at": iso(now), "updated_by": by}}, upsert=True)
    activity.log(db, "raast.settings", by=by, branch_id=branch_id, ref=branch_id, now=now,
                 detail=f"Raast QR {'on' if on else 'off'}: {name or 'no name'}, {mask(number) or 'no account'}"
                 + (" (ACCOUNT CHANGED)" if old["iban"] and number != old["iban"] else ""))
    return get(db, branch_id)


# ---------------------------------------------------------------- the code
def _crc(text: str) -> str:
    """CRC-16/CCITT-FALSE, four hex digits."""
    crc = 0xFFFF
    for byte in text.encode("ascii"):
        crc ^= byte << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021 if crc & 0x8000 else crc << 1) & 0xFFFF
    return f"{crc:04X}"


def _amount(value) -> str:
    text = f"{money(value):.2f}"
    return text[:-3] if text.endswith(".00") else text


def payload(iban: str, amount=None, until=None) -> str:
    def field(tag: str, value: str) -> str:
        return f"{tag}{len(value):02d}{value}"
    text = field("00", "02") + field("01", "12" if amount is not None else "11") + field("02", "00") + field("04", iban)
    if amount is not None:
        text += field("05", _amount(amount)) + field("07", until.strftime("%d%m%Y%H%M"))
    text += "1004"
    return text + _crc(text)


def qr(db, branch_id: str, amount, now_fn=now_pkt) -> dict | None:
    """{"image", "amount", "title", "account"} to pay `amount` to this branch, or None (switched off, or nothing to pay)."""
    if money(amount or 0) <= 0:
        return None
    s = get(db, branch_id)
    if not s["on"]:
        return None
    import segno                                  # here, not at the top: only a bill that shows the code needs it
    until = (now_fn() + timedelta(days=VALID_DAYS)).replace(hour=23, minute=59)
    code = segno.make(payload(s["iban"], amount, until), error="m", micro=False)
    return {"image": code.svg_data_uri(scale=4, border=3, dark="#000", light="#fff"), "amount": out(money(amount)),
            "title": s["title"], "account": mask(s["iban"])}


def for_bill(db, bill: dict, now_fn=now_pkt) -> dict | None:
    """The code for what is still to pay on this bill (discount, tax, points and earlier payments are already counted)."""
    if bill.get("status") not in ("UNPAID", "PARTIALLY_PAID") or bill.get("channel") == "foodpanda":
        return None
    if any(sent_already(o) for o in db["orders"].find({"_id": {"$in": bill.get("order_nos") or []}}, {"payment": 1})):
        return None                                   # nobody should pay the same food twice
    return qr(db, bill["branch_id"], bill["balance"], now_fn)


def sent_already(order: dict) -> bool:
    """An online transfer that staff already saw in the bank app."""
    return bool(((order.get("payment") or {}).get("transfer") or {}).get("received_by"))


def waits_for_call(db, order: dict) -> bool:
    """The code comes after the restaurant called: the app says so, instead of promising account details by phone."""
    from . import orders
    return order["status"] == orders.PENDING and orders.needs_call(order) and orders.needs_transfer(order) and get(db, order["branch_id"])["on"]


def for_order(db, order: dict, now_fn=now_pkt) -> dict | None:
    """The code on the customer's own order screen: online transfer chosen, nothing received yet."""
    from . import orders
    if order["status"] in (orders.REJECTED, orders.CANCELLED) or not orders.needs_transfer(order):
        return None
    if orders.needs_call(order) and order["status"] == orders.PENDING:
        return None                                   # the restaurant calls first; the order may still be refused
    return qr(db, order["branch_id"], order["total_pkr"], now_fn)
