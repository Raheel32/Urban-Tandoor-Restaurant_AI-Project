"""
Readable, never-repeating numbers for orders (ORD-2026-000001) and reservations (RES-2026-000001).

    counters collection:  {"_id": "orders-2026", "seq": 41}   one document per kind and year

* `$inc` on the counter is atomic, so two requests at the same moment always get different numbers.
* If the counter is ever reset or deleted while old records still exist, inserting the new record clashes with an existing
  _id. That clash is detected, the counter jumps past the highest number in use, and the insert is retried. A number is
  never reused (this was a real bug in the earlier Apps Script restaurant app).
"""
import logging

from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError

log = logging.getLogger(__name__)
COUNTERS = "counters"


def next_seq(db, counter: str, year: int) -> int:
    doc = db[COUNTERS].find_one_and_update({"_id": f"{counter}-{year}"}, {"$inc": {"seq": 1}},
                                           upsert=True, return_document=ReturnDocument.AFTER)
    return int(doc["seq"])


def repair_counter(db, collection: str, counter: str, prefix: str, year: int) -> None:
    """The counter is behind the records that exist. Move it past the highest number in use."""
    last = next(iter(db[collection].find({"_id": {"$regex": f"^{prefix}-{year}-"}}, {"_id": 1}).sort("_id", -1).limit(1)), None)
    highest = int(last["_id"].rsplit("-", 1)[1]) if last else 0
    db[COUNTERS].update_one({"_id": f"{counter}-{year}"}, {"$max": {"seq": highest}}, upsert=True)
    log.warning("Counter %s-%s was behind (reset?). Moved it to %d.", counter, year, highest)


def insert_numbered(db, collection: str, doc: dict, *, counter: str, prefix: str, year: int, number_field: str,
                    error_cls=RuntimeError) -> dict:
    """Give `doc` the next number (as _id and doc[number_field]) and insert it.
    A DuplicateKeyError for the same client_key (the same request sent twice at once) is re-raised for the caller."""
    for _ in range(5):
        number = f"{prefix}-{year}-{next_seq(db, counter, year):06d}"
        doc["_id"] = doc[number_field] = number
        try:
            db[collection].insert_one(doc)
            return doc
        except DuplicateKeyError:
            if doc.get("client_key") and db[collection].find_one({"client_key": doc["client_key"]}, {"_id": 1}):
                raise
            repair_counter(db, collection, counter, prefix, year)
    raise error_cls("Could not give the record a number. Please try again.")
