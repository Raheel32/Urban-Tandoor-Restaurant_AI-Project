"""
TAX INVOICES (docs/TAX_INVOICES.md). NOT CONNECTED, ON PURPOSE. Permission "tax.manage": only admins.

Restaurants in Karachi belong to the Sindh Revenue Board (SRB). SRB's public guide ("SRB POS API Cloud Based Integration
Guide", version 1.0, July 2026, www.srb.gos.pk) describes ONE address that takes one invoice at a time. This file can:

    off        nothing happens (the start)
    practice   shows for real paid bills what SRB would get, and warns where our bill and SRB's sum differ. Nothing is sent.
    test       the same, and a person can press "Send as test": transType "Test", with the user name SRB gave the restaurant

There is NO live mode. It is built when the owner and the accountant decided: which tax applies, the rates, how discounts
and delivery count. A wrong invoice at the tax office cannot be taken back, so the code refuses instead of guessing. No tax
number and no tax QR code is ever printed on a bill by this file.

    tax_settings  {_id: branch_id, mode, pos_id, name, ntn, rate_cash, rate_card}        tax_tests  {_id: bill_no, payload, answer ..}
    SRB_POS_USER, SRB_POS_PASS     only in the server's settings (.env, Render), never in the database or the dashboard
"""
import json
import logging
import os
import re
import urllib.request

from chatbot.clock import now_pkt
from . import activity
from .common import clean, iso
from .money import money, out

log = logging.getLogger(__name__)
SETTINGS, TESTS, URL = "tax_settings", "tax_tests", "https://pos.srb.gos.pk/ePOSGateway/v1/SalesInvoiceService.api"
MODES = {"off": "Off", "practice": "Practice (nothing is sent)", "test": "Test with SRB"}


class TaxError(Exception):
    def __init__(self, message: str, status: int = 422):
        super().__init__(message)
        self.status = status


def _login() -> tuple:
    return os.getenv("SRB_POS_USER", "").strip(), os.getenv("SRB_POS_PASS", "").strip()


def get(db, branch_id: str) -> dict:
    d = db[SETTINGS].find_one({"_id": branch_id}) or {}
    return {"mode": d.get("mode", "off"), **{k: d.get(k) for k in ("pos_id", "name", "ntn", "rate_cash", "rate_card", "updated_at", "updated_by")},
            "login_ready": all(_login())}


def save(db, branch_id: str, *, mode, pos_id=None, name=None, ntn=None, rate_cash=None, rate_card=None, by: str, now_fn=now_pkt) -> dict:
    if mode not in MODES:
        raise TaxError("Choose off, practice or test. There is no live mode yet (docs/TAX_INVOICES.md).")
    doc, now = {"mode": mode, "pos_id": None, "name": clean(name, 80) or None, "ntn": re.sub(r"\D", "", str(ntn or "").split("-")[0]) or None}, now_fn()
    if pos_id not in (None, ""):
        if not re.fullmatch(r"\d{1,9}", str(pos_id)):
            raise TaxError("The POS ID is a number that SRB gives.")
        doc["pos_id"] = int(pos_id)
    for key, given in (("rate_cash", rate_cash), ("rate_card", rate_card)):
        try:
            doc[key] = None if given in (None, "") else out(money(given))
        except ValueError:
            raise TaxError("Tax rates are numbers, for example 15.")
        if doc[key] is not None and not 0 <= doc[key] <= 50:
            raise TaxError("Tax rates are between 0 and 50.")
    if mode != "off" and (doc["rate_cash"] is None or doc["rate_card"] is None):
        raise TaxError("Type both tax rates. Ask the accountant: the app does not know which ones are right for you.")
    if mode == "test" and not (doc["pos_id"] and doc["name"] and doc["ntn"]):
        raise TaxError("For a test SRB needs the POS ID, the registered name and the NTN.")
    db[SETTINGS].update_one({"_id": branch_id}, {"$set": {**doc, "updated_at": iso(now), "updated_by": by}}, upsert=True)
    activity.log(db, "tax.settings", by=by, branch_id=branch_id, ref=branch_id, now=now, detail=f"Tax invoices: {MODES[mode]}")
    return get(db, branch_id)


def build(bill: dict, s: dict) -> dict:
    """What SRB would get for this paid bill, after SRB's own sum: tax = (sale + service + extra) x rate; the discount comes
    off after the tax. `questions` = where that is not the same as our bill."""
    ways = {p["method"] for p in bill.get("payments") or []}
    cash = ways == {"cash"}
    rate = money(s["rate_cash"] if cash else s["rate_card"])
    service = sum((money(c["amount"]) for c in bill.get("charges") or [] if c["kind"] == "percent"), money(0))
    extra = sum((money(c["amount"]) for c in bill.get("charges") or [] if c["kind"] != "percent"), money(0)) + money(bill.get("delivery_fee") or 0)
    sale = money(bill["subtotal"])
    off = money((bill.get("discount") or {}).get("amount", 0)) + money(bill.get("points") or 0)
    tax = money((sale + service + extra) * rate / 100)
    net = sale + service + extra + tax - off
    questions = []
    if net != money(bill["total"]):
        questions.append(f"The guest paid PKR {bill['total']:,}, but SRB's sum gives PKR {out(net):,}. Is the tax already inside your prices, or added on top?")
    if off:
        questions.append("There is a discount or points: SRB works out the tax before it.")
    if money(bill.get("delivery_fee") or 0):
        questions.append("Is the delivery charge taxed?")
    if len(ways) > 1:
        questions.append("Paid in two ways: which tax rate counts?")
    if "foodpanda" in ways:
        questions.append("A Foodpanda order: who reports it, you or Foodpanda?")
    return {"payload": {"posId": s.get("pos_id") or 0, "name": s.get("name") or "", "ntn": s.get("ntn") or "",
                        "invoiceDateTime": str(bill.get("paid_at") or bill["created_at"])[:19].replace("T", " "), "invoiceType": 1,
                        "invoiceId": bill["bill_no"], "rateValue": out(rate), "saleValue": out(sale), "taxAmount": out(tax), "discountAmount": out(off),
                        "serviceCharges": out(service), "extraCharges": out(extra), "netAmount": out(net), "consumerName": "N/A", "consumerMobile": "N/A",
                        "consumerEmail": "N/A", "consumerNTN": "N/A", "address": "N/A", "cpcCode": "N/A", "extraInf": "N/A",
                        "modeOfPay": "Cash" if cash else "Card", "transType": "Test"},
            "questions": questions}


def overview(db, branch_id: str) -> dict:
    from . import bills
    s, rows = get(db, branch_id), []
    if s["mode"] != "off":
        for b in db["bills"].find({"branch_id": branch_id, "status": "PAID"}, {"_id": 1}).sort("paid_at", -1).limit(10):
            bill, t = bills.get_bill(db, b["_id"]), db[TESTS].find_one({"_id": b["_id"]})
            rows.append({"bill_no": bill["bill_no"], "paid": bill["total"], **build(bill, s),
                         "test": t and {k: t.get(k) for k in ("ok", "message", "srb_no", "at", "by")}})
    return {**s, "modes": MODES, "rows": rows}


def send_test(db, branch_id: str, bill_no: str, *, by: str, now_fn=now_pkt) -> dict:
    """One bill, sent by a person, always as transType "Test"."""
    from . import bills
    s, now = get(db, branch_id), now_fn()
    if s["mode"] != "test":
        raise TaxError("Switch on Test with SRB first.", 409)
    if not s["login_ready"]:
        raise TaxError("SRB_POS_USER and SRB_POS_PASS are not set on the server (Render > Environment).", 409)
    bill = bills.get_bill(db, bill_no)
    if bill["branch_id"] != branch_id or bill["status"] != bills.PAID:
        raise TaxError("Choose a paid bill of this branch.", 409)
    if (db[TESTS].find_one({"_id": bill_no}) or {}).get("ok"):
        raise TaxError("SRB already accepted this test.", 409)
    payload = build(bill, s)["payload"]
    try:
        answer = _post({**payload, "posUser": _login()[0], "posPass": _login()[1]})
    except Exception as exc:
        log.warning("SRB test for %s failed: %s", bill_no, type(exc).__name__)
        raise TaxError("SRB did not answer. Try again later.", 502)
    ok = str(answer.get("resCode")) == "00" and bool(answer.get("srbInvoiceId"))
    said = answer.get("message") or answer.get("error") or answer.get("resMessage") or answer.get("status") or f"Answer {answer.get('resCode')}"
    doc = {"branch_id": branch_id, "payload": payload, "ok": ok, "message": "Accepted" if ok else clean(str(said), 200),
           "srb_no": clean(str(answer.get("srbInvoiceId") or ""), 40) or None, "at": iso(now), "by": by}
    db[TESTS].replace_one({"_id": bill_no}, doc, upsert=True)
    activity.log(db, "tax.test", by=by, branch_id=branch_id, ref=bill_no, now=now, detail="Test invoice " + ("accepted" if ok else "refused"))
    return doc


def _post(body: dict) -> dict:
    request = urllib.request.Request(URL, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(request, timeout=20) as r:                                  # a fixed https address
        found = json.loads(r.read(100_000))
    return found if isinstance(found, dict) else {}
