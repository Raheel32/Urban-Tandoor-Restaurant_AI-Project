"""
ROOM PRICES: a family hall, a lounge, a private room (docs/ROOMS.md).

Store settings > Room prices (permission "charges.manage"). A room is an AREA of tables with a percent on the food, a fixed
charge, or both. Dish prices on the menu stay the same: the guest sees the room's price as its own lines on the bill.

    guest orders at a table of the room ──► the price of that moment is kept on the order ──► the bill gets the lines by itself

* The guest is told BEFORE ordering (table screen, order summary), and a later change of the price never touches an order.
* The fixed charge is taken once per visit, also when the table gets two bills.
* Taking a room price off a bill needs somebody who may approve discounts (app/charges.py remove).

    billing_settings.rooms   [{area, percent, fee}]        the tables themselves carry `area` (app/reservations.py)
    orders.room              {area, percent, fee}
"""
from chatbot.clock import now_pkt
from . import activity
from .common import clean, iso
from .money import money, out

SETTINGS = "billing_settings"
MAIN, MAX_ROOMS, MAX_PERCENT, MAX_FEE = "Main hall", 8, 50, 200_000
PERCENT_ID, FEE_ID = "room-percent", "room-fee"


class RoomError(ValueError):
    pass


def get(db, branch_id: str) -> list:
    return (db[SETTINGS].find_one({"_id": branch_id}, {"rooms": 1}) or {}).get("rooms") or []


def text(room: dict) -> str:
    """'Family hall: 10% more on the food, and PKR 2,000 for the room, once per visit.'"""
    parts = [f"{room['percent']:g}% more on the food" if room.get("percent") else None,
             f"PKR {room['fee']:,} for the room, once per visit" if room.get("fee") else None]
    return f"{room['area']}: {', and '.join(p for p in parts if p)}."


def for_table(db, branch_id: str, table_no) -> dict | None:
    rooms = {r["area"]: r for r in get(db, branch_id)}
    if not rooms or table_no is None:
        return None
    table = db["tables"].find_one({"branch_id": branch_id, "table_no": table_no}, {"area": 1}) or {}
    return rooms.get(table.get("area"))


def _number(value, most, what: str):
    n = money(value or 0)                                  # not a number -> ValueError with a clear text
    if not 0 <= n <= most:
        raise RoomError(f"{what}: from 0 to {most:,}.")
    return out(n)


def save(db, branch_id: str, rows: list, *, by: str, now_fn=now_pkt) -> list:
    """rows: [{"area", "percent", "fee", "tables": [numbers]}]. The chosen tables move into the room; tables taken out of a
    room go back to the main hall."""
    if len(rows or []) > MAX_ROOMS:
        raise RoomError(f"At most {MAX_ROOMS} rooms.")
    rooms, where, names = [], {}, set()
    known = {t["table_no"] for t in db["tables"].find({"branch_id": branch_id}, {"table_no": 1})}
    for row in rows or []:
        area = clean(row.get("area"), 20)
        if len(area) < 2 or area.lower() == MAIN.lower():
            raise RoomError(f'Give the room a name, for example Family hall. "{MAIN}" is for all other tables.')
        if area.lower() in names:
            raise RoomError(f'Two rooms are called "{area}".')
        names.add(area.lower())
        room = {"area": area, "percent": _number(row.get("percent"), MAX_PERCENT, f"{area}, percent"),
                "fee": _number(row.get("fee"), MAX_FEE, f"{area}, room charge")}
        if not room["percent"] and not room["fee"]:
            raise RoomError(f"{area}: type a percent, a room charge, or both.")
        numbers = [int(n) for n in row.get("tables") or []]
        if not numbers or not set(numbers) <= known:
            raise RoomError(f"{area}: choose its tables.")
        for n in numbers:
            if n in where:
                raise RoomError(f"Table {n} is in {where[n]} and in {area}. A table is in one room.")
            where[n] = area
        rooms.append(room)
    now, before = iso(now_fn()), {r["area"] for r in get(db, branch_id)} | {r["area"] for r in rooms}
    db["tables"].update_many({"branch_id": branch_id, "area": {"$in": sorted(before)}, "table_no": {"$nin": sorted(where)}},
                             {"$set": {"area": MAIN, "updated_at": now}})
    for room in rooms:
        db["tables"].update_many({"branch_id": branch_id, "table_no": {"$in": [n for n, a in where.items() if a == room["area"]]}},
                                 {"$set": {"area": room["area"], "updated_at": now}})
    db[SETTINGS].update_one({"_id": branch_id}, {"$set": {"rooms": rooms, "rooms_at": now, "rooms_by": by}}, upsert=True)
    activity.log(db, "room.settings", by=by, branch_id=branch_id, ref=branch_id,
                 detail="Room prices: " + (" ".join(text(r) for r in rooms) or "none"))
    return rooms


def bill_lines(db, orders: list, visit: str | None, now_text: str) -> list:
    """The charges a new bill gets by itself. Only when every order on it was eaten at a table."""
    if not orders or any(o["order_type"] != "dine_in" for o in orders):
        return []
    room = next((o["room"] for o in orders if o.get("room")), None)
    if room is None:
        return []
    row = {"by": "room price", "at": now_text}
    lines = [{"id": PERCENT_ID, "label": room["area"], "kind": "percent", "value": room["percent"], **row}] if room.get("percent") else []
    if room.get("fee") and not (visit and db["bills"].find_one({"visit": visit, "status": {"$ne": "VOID"}, "charges.id": FEE_ID}, {"_id": 1})):
        lines.append({"id": FEE_ID, "label": f"{room['area']} charge", "kind": "amount", "value": room["fee"], **row})
    return lines
