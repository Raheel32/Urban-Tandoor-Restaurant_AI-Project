"""
DELIVERY ZONES - which areas each branch delivers to, and what it costs. One place for the rule, shared by the chat, the
customer app, the staff page and the order service, so the fee can never disagree between them.

    "House 12, Block 13-D, Gulshan-e-Iqbal"  ──► quote() ──► {area: Gulshan-e-Iqbal, branch: Gulshan-e-Iqbal,
                                                              fee 100, minimum 800, free above 2,500, about 30 min}

* A zone is one area of one branch: its name, the other spellings people type ("gulshan", "gulshan iqbal"), the delivery
  fee, the minimum order, the order total above which delivery is free, the time in minutes, and an on/off switch
  (switch an area off for rain or a rider shortage).
* The area is found from what the customer picked (the app's area list, or the chat's check_delivery tool) or, when they
  only typed an address, from the words in the address. The longest matching spelling wins ("gulistan e johar" before
  "johar"), so a saved address keeps working.
* A branch with NO zones works as before: DELIVERY_FEE_PKR / MIN_DELIVERY_ORDER_PKR in .env (or "the restaurant confirms
  the charge by phone"). As soon as a branch has zones, every delivery from it must be in one of them.
* Sample Karachi areas are added ONCE, the first time the app starts (DELIVERY_SAMPLE_ZONES=true). After that, staff own the
  list (Delivery areas screen): deleting all of them never brings the samples back.

See docs/DELIVERY.md.
"""
import csv
import io
import logging
import re

from chatbot.clock import now_pkt
from . import activity
from . import config
from .common import clean, find_branch, iso

log = logging.getLogger(__name__)

ZONES = "delivery_zones"
FLAGS = "setup_flags"
SEEDED_FLAG = "delivery_zones_seeded"

# The sample areas (Karachi). Fee, minimum order and minutes are a starting point for staff to change, not real prices.
SAMPLE_ZONES = {
    "PECHS": [
        ("PECHS", "pechs, p e c h s", 100, 800, 30),
        ("Shahrah-e-Faisal", "shahrah e faisal, shahra e faisal, sharah e faisal, shahrae faisal", 100, 800, 30),
        ("Tariq Road", "tariq road", 100, 800, 30),
        ("Bahadurabad", "bahadurabad, bahadur abad", 150, 800, 35),
        ("Karsaz", "karsaz", 150, 1000, 35),
        ("Jamshed Road", "jamshed road", 150, 1000, 40),
        ("Saddar", "saddar", 200, 1200, 45),
        ("Clifton", "clifton", 250, 1500, 50),
        ("DHA", "dha, defence, defense", 250, 1500, 50),
    ],
    "Gulshan-e-Iqbal": [
        ("Gulshan-e-Iqbal", "gulshan e iqbal, gulshan iqbal, gulshan", 100, 800, 30),
        ("NIPA", "nipa", 100, 800, 30),
        ("University Road", "university road", 100, 800, 30),
        ("Abul Hassan Isphahani Road", "abul hassan isphahani, abul hasan isphahani, isphahani road, ispahani road",
         150, 1000, 35),
        ("Gulistan-e-Johar", "gulistan e johar, gulistan e jauhar, johar, jauhar", 150, 1000, 40),
        ("Federal B Area", "federal b area, fb area, f b area", 200, 1200, 45),
        ("Scheme 33", "scheme 33", 200, 1200, 45),
        ("Safoora", "safoora, safora", 200, 1200, 45),
        ("North Nazimabad", "north nazimabad, n nazimabad", 250, 1500, 50),
    ],
}


class DeliveryError(Exception):
    """Shown to the customer or staff as it is. `code` tells the caller what went wrong (no_area, unknown_area, paused)."""

    def __init__(self, message: str, status: int = 422, code: str = "invalid"):
        super().__init__(message)
        self.status, self.code = status, code


# ------------------------------------------------------------------ words
def words(text) -> str:
    """'Block 13-D, Gulshan-e-Iqbal.' -> 'block 13 d gulshan e iqbal' (lower case, letters and digits only)."""
    return " ".join(re.sub(r"[^a-z0-9]+", " ", str(text or "").lower()).split())


def slug(text) -> str:
    return re.sub(r"[^a-z0-9]+", "-", str(text or "").lower()).strip("-")[:40] or "area"


def spellings(zone: dict) -> list:
    """Every way to write this area, as plain words, longest first."""
    found = {words(zone["area"])} | {words(a) for a in zone.get("aliases") or []}
    return sorted((w for w in found if w), key=len, reverse=True)


# ------------------------------------------------------------------ reading
def public(zone: dict) -> dict:
    return {k: v for k, v in zone.items() if k != "_id"}


def list_zones(db, branch_id: str | None = None, active_only: bool = False) -> list:
    query: dict = {}
    if branch_id:
        query["branch_id"] = branch_id
    if active_only:
        query["active"] = True
    return [public(z) for z in db[ZONES].find(query).sort([("branch_id", 1), ("fee_pkr", 1), ("area", 1)])]


def has_zones(db, branch_id: str | None = None) -> bool:
    """True when this branch (or, without a branch, any branch) uses delivery zones."""
    return db[ZONES].find_one({"branch_id": branch_id} if branch_id else {}, {"_id": 1}) is not None


def area_names(db, branch_id: str | None = None, limit: int = 12) -> str:
    names = [z["area"] for z in list_zones(db, branch_id, active_only=True)]
    more = f" and {len(names) - limit} more" if len(names) > limit else ""
    return ", ".join(names[:limit]) + more


def match(db, text, branch_id: str | None = None) -> list:
    """The zones whose name or spelling appears in `text` (as whole words), best match first. The longest spelling wins;
    on a tie, the given branch's zone comes first."""
    said = f" {words(text)} "
    if not said.strip():
        return []
    hits = []
    for z in db[ZONES].find({}):
        best = next((w for w in spellings(z) if f" {w} " in said), None)
        if best:
            hits.append((len(best), z.get("branch_id") == branch_id, z))
    hits.sort(key=lambda h: (-h[0], not h[1], h[2]["area"]))
    return [public(h[2]) for h in hits]


def find_zone(db, ref, branch_id: str | None = None) -> dict | None:
    """A zone by its id ('UTG-KHI-002:nipa') or by what the customer typed ('nipa chowrangi', 'Gulshan')."""
    ref = clean(ref, 120)
    if not ref:
        return None
    by_id = db[ZONES].find_one({"_id": ref})
    if by_id:
        return public(by_id)
    found = match(db, ref, branch_id)
    return found[0] if found else None


# ------------------------------------------------------------------ the quote
def quote(db, *, area=None, address=None, landmark=None, branch_id: str | None = None, subtotal=None) -> dict:
    """Which branch delivers to this area, the fee for this order total, the minimum order and the time.
    Raises DeliveryError when the area is unknown, not given, or switched off."""
    zone = None
    if area:
        zone = find_zone(db, area, branch_id)
        if zone is None:
            raise DeliveryError(f"Sorry, we don't deliver to '{clean(area, 60)}' yet. We deliver to: "
                                f"{area_names(db)}.", code="unknown_area")
    else:
        found = match(db, f"{address or ''} {landmark or ''}", branch_id)
        if not found:
            raise DeliveryError("Which area is the address in? Please add the area (for example "
                                f"{area_names(db, limit=4)}).", code="no_area")
        zone = found[0]
    if not zone.get("active", True):
        raise DeliveryError(f"Delivery to {zone['area']} is paused right now. Pickup is still possible.", 409, "paused")
    fee = float(zone.get("fee_pkr") or 0)
    minimum = float(zone.get("min_order_pkr") or 0)
    free_above = zone.get("free_above_pkr")
    total = float(subtotal) if subtotal is not None else None
    free = total is not None and free_above is not None and total >= float(free_above)
    out = {"zone_id": zone["zone_id"], "area": zone["area"], "branch_id": zone["branch_id"],
           "branch_name": zone.get("branch_name"), "fee_pkr": 0 if free else _num(fee), "usual_fee_pkr": _num(fee),
           "min_order_pkr": _num(minimum), "free_above_pkr": _num(free_above) if free_above is not None else None,
           "eta_minutes": zone.get("eta_minutes"), "free": free}
    if total is not None:
        out["short_for_min_pkr"] = _num(max(0.0, minimum - total))
        out["short_for_free_pkr"] = (_num(max(0.0, float(free_above) - total))
                                     if free_above is not None and not free else 0)
    return out


def _num(value):
    value = float(value)
    return int(value) if value == int(value) else round(value, 2)


# ------------------------------------------------------------------ changing zones (staff)
def _money(value, name: str, allow_none: bool = False):
    if value in (None, "") and allow_none:
        return None
    try:
        number = float(str(value).replace(",", "").strip())
    except ValueError:
        raise DeliveryError(f"{name} must be a number.")
    if not 0 <= number <= 100_000:
        raise DeliveryError(f"{name} must be between 0 and 100,000.")
    return _num(number)


def save_zone(db, *, branch, area, fee_pkr, min_order_pkr=0, free_above_pkr=None, eta_minutes=40, aliases=None,
              active: bool = True, zone_id: str | None = None, by: str = "staff", now_fn=now_pkt) -> dict:
    """Add a new area, or change one (zone_id given). Every spelling must belong to ONE area only, so an address can
    never match two areas by accident."""
    b = find_branch(db, branch)
    if b is None:
        raise DeliveryError(f"Unknown branch '{branch}'.", 404)
    name = clean(area, 60)
    if len(name) < 2:
        raise DeliveryError("Give the area a name (2 to 60 characters).")
    old = db[ZONES].find_one({"_id": zone_id}) if zone_id else None
    if zone_id and old is None:
        raise DeliveryError(f"Area {zone_id} was not found.", 404)
    if aliases is None and old:
        aliases = old.get("aliases")                  # not given: keep the spellings it has
    if isinstance(aliases, str):
        aliases = aliases.split(",")
    extra = sorted({clean(a, 60) for a in aliases or [] if words(a)})[:15]
    try:
        minutes = int(float(eta_minutes))
    except (TypeError, ValueError):
        raise DeliveryError("Delivery time must be a number of minutes.")
    if not 5 <= minutes <= 240:
        raise DeliveryError("Delivery time must be between 5 and 240 minutes.")
    zid = zone_id or f"{b['_id']}:{slug(name)}"
    if not zone_id and db[ZONES].find_one({"_id": zid}):
        raise DeliveryError(f"{b['branch_name']} already has an area called {name}.", 409)
    doc = {"_id": zid, "zone_id": zid, "branch_id": b["_id"], "branch_name": b["branch_name"], "area": name,
           "aliases": extra, "fee_pkr": _money(fee_pkr, "Delivery fee"),
           "min_order_pkr": _money(min_order_pkr or 0, "Minimum order"),
           "free_above_pkr": _money(free_above_pkr, "Free delivery above", allow_none=True),
           "eta_minutes": minutes, "active": bool(active)}
    mine = set(spellings(doc))
    for other in db[ZONES].find({"_id": {"$ne": zid}}):
        clash = mine & set(spellings(other))
        if clash:
            raise DeliveryError(f"'{sorted(clash)[0]}' is already a spelling of {other['area']} "
                                f"({other.get('branch_name')}). Each spelling can belong to one area only.", 409)
    now = iso(now_fn())
    who = clean(by, 60) or "staff"
    doc.update({"updated_at": now, "updated_by": who, "created_at": (old or {}).get("created_at", now),
                "sample": False})                    # once staff have saved it, it is their area, not a sample
    db[ZONES].replace_one({"_id": zid}, doc, upsert=True)
    activity.log(db, "delivery.zone_saved" if old else "delivery.zone_added", by=who, branch_id=b["_id"], ref=zid,
                 now=now_fn(), detail=f"{name}: fee PKR {doc['fee_pkr']:,}, minimum PKR {doc['min_order_pkr']:,}, "
                                      f"{minutes} min" + ("" if doc["active"] else " (paused)"))
    return public(doc)


def set_active(db, zone_id: str, active: bool, *, by: str = "staff", now_fn=now_pkt) -> dict:
    zone = db[ZONES].find_one({"_id": zone_id})
    if zone is None:
        raise DeliveryError(f"Area {zone_id} was not found.", 404)
    db[ZONES].update_one({"_id": zone_id}, {"$set": {"active": bool(active), "updated_at": iso(now_fn()),
                                                    "updated_by": clean(by, 60) or "staff"}})
    activity.log(db, "delivery.zone_switched", by=clean(by, 60) or "staff", branch_id=zone["branch_id"], ref=zone_id,
                 now=now_fn(), detail=f"Delivery to {zone['area']} {'switched on' if active else 'paused'}")
    return public(db[ZONES].find_one({"_id": zone_id}))


def delete_zone(db, zone_id: str, *, by: str = "staff", now_fn=now_pkt) -> None:
    zone = db[ZONES].find_one({"_id": zone_id})
    if zone is None:
        raise DeliveryError(f"Area {zone_id} was not found.", 404)
    db[ZONES].delete_one({"_id": zone_id})
    activity.log(db, "delivery.zone_deleted", by=clean(by, 60) or "staff", branch_id=zone["branch_id"], ref=zone_id,
                 now=now_fn(), detail=f"{zone['area']} removed")


CSV_COLUMNS = ("Branch", "Area", "Fee", "Minimum order", "Free above", "Minutes", "Other spellings", "Active")


def import_csv(db, text: str, *, by: str = "staff", now_fn=now_pkt) -> dict:
    """Add or update areas from a CSV file (Excel: File > Save As > CSV). Columns: see CSV_COLUMNS. A row whose branch
    and area already exist updates that area. Every row is checked; bad rows are reported, good rows are saved."""
    reader = csv.DictReader(io.StringIO(text.lstrip("﻿")))
    have = {c.strip().lower() for c in reader.fieldnames or []}
    missing = [c for c in ("Branch", "Area", "Fee") if c.lower() not in have]
    if missing:
        raise DeliveryError(f"The file needs the columns {', '.join(CSV_COLUMNS)} (missing: {', '.join(missing)}).")
    saved, problems = 0, []
    for n, raw in enumerate(reader, start=2):
        row = {str(k or "").strip().lower(): (v or "").strip() for k, v in raw.items()}
        if not any(row.values()):
            continue
        b = find_branch(db, row.get("branch"))
        existing = f"{b['_id']}:{slug(row.get('area'))}" if b else None
        try:
            save_zone(db, branch=row.get("branch"), area=row.get("area"), fee_pkr=row.get("fee"),
                      min_order_pkr=row.get("minimum order") or 0,
                      free_above_pkr=row.get("free above") if "free above" in row else config.DELIVERY_FREE_ABOVE_PKR,
                      eta_minutes=row.get("minutes") or 40, aliases=row.get("other spellings"),
                      active=row.get("active", "yes").lower() not in ("no", "false", "0", "off", "paused"),
                      zone_id=existing if existing and db[ZONES].find_one({"_id": existing}) else None,
                      by=by, now_fn=now_fn)
            saved += 1
        except DeliveryError as exc:
            problems.append(f"Row {n}: {exc}")
    return {"saved": saved, "problems": problems}


def export_csv(db, branch_id: str | None = None) -> str:
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(CSV_COLUMNS)
    for z in list_zones(db, branch_id):
        w.writerow([z.get("branch_name"), z["area"], z["fee_pkr"], z.get("min_order_pkr") or 0,
                    "" if z.get("free_above_pkr") is None else z["free_above_pkr"], z.get("eta_minutes"),
                    ", ".join(z.get("aliases") or []), "yes" if z.get("active", True) else "no"])
    return out.getvalue()


# ------------------------------------------------------------------ the sample areas (once)
def ensure_sample_zones(db, now_fn=now_pkt) -> int:
    """Add the sample areas the FIRST time (DELIVERY_SAMPLE_ZONES=true). Never again after that, even if staff delete them."""
    if not config.DELIVERY_SAMPLE_ZONES or db[FLAGS].find_one({"_id": SEEDED_FLAG}) or has_zones(db):
        return 0
    added, now = 0, iso(now_fn())
    for branch_name, rows in SAMPLE_ZONES.items():
        b = find_branch(db, branch_name)
        if b is None:
            continue
        for area, aliases, fee, minimum, minutes in rows:
            zid = f"{b['_id']}:{slug(area)}"
            db[ZONES].update_one({"_id": zid}, {"$setOnInsert": {
                "zone_id": zid, "branch_id": b["_id"], "branch_name": b["branch_name"], "area": area,
                "aliases": [a.strip() for a in aliases.split(",") if a.strip()], "fee_pkr": fee, "min_order_pkr": minimum,
                "free_above_pkr": config.DELIVERY_FREE_ABOVE_PKR, "eta_minutes": minutes, "active": True,
                "sample": True, "created_at": now, "updated_at": now, "updated_by": "sample data"}}, upsert=True)
            added += 1
    if added:
        db[FLAGS].update_one({"_id": SEEDED_FLAG}, {"$set": {"at": now, "zones": added}}, upsert=True)
        log.info("Added %d sample delivery areas (change them on the staff page: Delivery areas).", added)
    return added


def ensure_zone_indexes(db) -> None:
    db[ZONES].create_index([("branch_id", 1), ("area", 1)])
