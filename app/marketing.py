"""Marketing consent: who said YES to offers (Phase 9, docs/MARKETING.md).

The rule: a customer only gets offers if THEY ticked the box. Nothing is ticked for them.
  * at sign-up (app Login screen) and at checkout there is an unticked box "Send me offers and new deals"
  * in Account they can switch it on or off at any time
  * in the chat, "stop" / "offers band karo" switches it off (never on)
  * deleting the account ("Forget me") deletes the consent too

One document per phone number in the `marketing` collection, for customers with an account AND guests who ticked the box
at checkout:
    {_id: "+923001234567", name, ok: true/false, at, source: signup|checkout|account|chat|staff,
     history: [{ok, at, source}]  <- proof of when and where they agreed (the last 20 changes)}

Staff see the list on the "Leads" screen with masked numbers (leads.view). Downloading the CSV with full numbers is for
managers only (leads.export) and every download is written to the activity log."""
import csv
import io
from datetime import datetime, timedelta

from chatbot.clock import now_pkt
from . import activity
from .common import clean, iso
from .orders import ORDERS, mask_phone, normalize_phone

MARKETING = "marketing"
SOURCES = {"signup": "Sign-up", "checkout": "Checkout", "account": "Account screen", "chat": "Chat", "staff": "Staff"}
HISTORY_KEEP = 20


def get(db, phone) -> dict | None:
    p = normalize_phone(phone)
    return db[MARKETING].find_one({"_id": p}) if p else None


def status(db, phone) -> dict:
    """What the customer sees in Account: {"ok", "at", "source"}. No record = no (never asked = no)."""
    doc = get(db, phone)
    if not doc:
        return {"ok": False, "at": None, "source": None}
    return {"ok": bool(doc.get("ok")), "at": doc.get("at"), "source": doc.get("source")}


def set_consent(db, phone, ok: bool, *, source: str, name: str | None = None, by: str | None = None,
                now_fn=now_pkt) -> dict:
    """Record a yes or a no. Only a change is written (ticking yes twice keeps the first date)."""
    p = normalize_phone(phone)
    if not p:
        raise ValueError("A Pakistani mobile number is needed.")
    if source not in SOURCES:
        raise ValueError(f"Unknown source {source!r}")
    ok = bool(ok)
    now = iso(now_fn())
    doc = db[MARKETING].find_one({"_id": p})
    if doc is not None and bool(doc.get("ok")) == ok:
        if name and not doc.get("name"):
            db[MARKETING].update_one({"_id": p}, {"$set": {"name": clean(name, 60)}})
        return status(db, p)
    if doc is None and not ok:
        return status(db, p)                              # "no" for someone who never said yes: nothing to keep
    change = {"ok": ok, "at": now, "source": source}
    update = {"$set": {**change, "updated_at": now}, "$push": {"history": {"$each": [change], "$slice": -HISTORY_KEEP}}}
    if name:
        update["$set"]["name"] = clean(name, 60)
    db[MARKETING].update_one({"_id": p}, update, upsert=True)
    activity.log(db, "customer.offers_on" if ok else "customer.offers_off", by=by or f"customer ({SOURCES[source]})",
                 ref=mask_phone(p), detail=f"offers {'yes' if ok else 'no'} via {SOURCES[source]}", now=now_fn())
    return status(db, p)


def opt_out(db, phone, *, source: str = "chat", now_fn=now_pkt) -> bool:
    """'Stop sending me offers'. True when a yes was switched off. Never tells anyone whether the number was on the list."""
    doc = get(db, phone)
    if not doc or not doc.get("ok"):
        return False
    set_consent(db, phone, False, source=source, now_fn=now_fn)
    return True


def forget(db, phone) -> None:
    """The account was deleted: the consent goes too."""
    p = normalize_phone(phone)
    if p:
        db[MARKETING].delete_one({"_id": p})


# ---------------------------------------------------------------- staff: the Leads screen
def _order_stats(db, phone: str) -> dict:
    orders = list(db[ORDERS].find({"customer.phone": phone}, {"branch_id": 1, "created_at": 1}).sort("created_at", -1))
    return {"orders": len(orders), "last_order": (orders[0].get("created_at") or "")[:10] if orders else None,
            "last_branch": orders[0].get("branch_id") if orders else None,
            "branches": sorted({o.get("branch_id") for o in orders if o.get("branch_id")})}


def leads(db, *, consent: str = "yes", source: str | None = None, branch_id: str | None = None,
          since: str | None = None, ordered_within_days: int | None = None, now_fn=now_pkt, limit: int = 500) -> list:
    """The list for staff, newest change first. consent = yes | no | all; branch = has ordered at that branch;
    since = said yes/no on or after this date; ordered_within_days = has an order in the last N days."""
    query: dict = {}
    if consent in ("yes", "no"):
        query["ok"] = consent == "yes"
    if source:
        query["source"] = source
    if since:
        query["at"] = {"$gte": str(since)}
    cutoff = None
    if ordered_within_days:
        cutoff = (now_fn() - timedelta(days=int(ordered_within_days))).date().isoformat()
    rows = []
    for doc in db[MARKETING].find(query).sort("at", -1).limit(max(1, min(int(limit), 5000))):
        stats = _order_stats(db, doc["_id"])
        if branch_id and branch_id not in stats["branches"]:
            continue
        if cutoff and not (stats["last_order"] and stats["last_order"] >= cutoff):
            continue
        rows.append({"phone": doc["_id"], "phone_masked": mask_phone(doc["_id"]), "name": doc.get("name"),
                     "ok": bool(doc.get("ok")), "at": doc.get("at"), "source": doc.get("source"),
                     "first_yes": next((h["at"] for h in doc.get("history") or [] if h.get("ok")), None), **stats})
    return rows


def counts(db) -> dict:
    yes = db[MARKETING].count_documents({"ok": True})
    no = db[MARKETING].count_documents({"ok": False})
    return {"yes": yes, "no": no}


def export_csv(db, rows: list) -> str:
    """The download: ONLY people who said yes, whatever the screen's filter shows. Full numbers (to send offers)."""
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["name", "phone", "offers_since", "how", "orders", "last_order", "last_branch"])
    for r in rows:
        if not r["ok"]:
            continue
        w.writerow([_safe(r.get("name")), r["phone"], (r.get("at") or "")[:10], SOURCES.get(r.get("source"), ""),
                    r["orders"], r.get("last_order") or "", r.get("last_branch") or ""])
    return out.getvalue()


def _safe(value) -> str:
    """A name like '=HYPERLINK(...)' must not run as a formula when the CSV is opened in Excel."""
    text = clean(value, 60) or ""
    return "'" + text if text[:1] in ("=", "+", "-", "@") else text


def log_export(db, rows: list, *, by: str, filters: str, now: datetime | None = None) -> None:
    n = sum(1 for r in rows if r["ok"])
    activity.log(db, "leads.exported", by=by, ref=f"{n} numbers", detail=f"marketing CSV downloaded ({filters})",
                 now=now)
