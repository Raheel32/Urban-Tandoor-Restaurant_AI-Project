"""
BANNERS at the top of the ordering app's first screen (docs/MENU.md): photos the restaurant uploads, then its deals.

    Store settings > Banners (permission "store.manage")

* A banner opens a dish's category, the deals, or nothing. One that opens a dish is hidden while this dish is not on sale here.
* Deals come from the deals themselves (app/deals.py): only the ones that can be ordered at this branch right now.
* Photos are cut to 1200 x 500 and stored as WebP (about 60-120 KB) in the database, like the dish pictures.

    banners         {_id, title, text, link: {kind: "dish" | "deals" | None, id}, branch_ids: [] = every branch, on, until, sort, photo_at}
    banner_photos   {_id: banner id, data}
    menu_settings   show_deal_banners
"""
import secrets
from datetime import date

from bson.binary import Binary

from chatbot.clock import now_pkt
from . import activity, deals, menu_settings
from .common import clean, iso

COLLECTION, PHOTOS = "banners", "banner_photos"
MAX_BANNERS, MAX_DEALS, MAX_BYTES, SIZE = 8, 4, 4_000_000, (1200, 500)


class BannerError(Exception):
    def __init__(self, message: str, status: int = 422):
        super().__init__(message)
        self.status = status


def _photo(raw: bytes) -> bytes:
    from .images import to_webp
    if len(raw) > MAX_BYTES:
        raise BannerError("The photo is too big (4 MB at most).", 413)
    try:
        return to_webp(raw, *SIZE)
    except Exception:
        raise BannerError("This file is not a photo that can be read. Use a JPG or PNG.")


def get(db, banner_id) -> dict:
    doc = db[COLLECTION].find_one({"_id": str(banner_id or "")})
    if doc is None:
        raise BannerError("This banner was not found.", 404)
    return doc


def rows(db, branch_id: str) -> list:
    return list(db[COLLECTION].find({"$or": [{"branch_ids": []}, {"branch_ids": branch_id}]}).sort([("sort", 1), ("_id", 1)]))


def save(db, *, banner_id=None, title, text=None, dish_id=None, link=None, branch_ids: list, on: bool = True, until=None,
         photo: bytes | None = None, by: str, now_fn=now_pkt) -> dict:
    now, old = now_fn(), get(db, banner_id) if banner_id else None
    name = clean(title, 40)
    if not name or len(name) < 3:
        raise BannerError("Give the banner a title (3 to 40 letters).")
    if old is None and not photo:
        raise BannerError("Choose a photo first.")
    if old is None and db[COLLECTION].count_documents({}) >= MAX_BANNERS:
        raise BannerError(f"At most {MAX_BANNERS} banners. Delete an old one first.", 409)
    if until:
        try:
            until = date.fromisoformat(str(until)).isoformat()
        except ValueError:
            raise BannerError("The last day must look like 2026-12-31.")
    kind = link if link in ("dish", "deals") else None
    if kind == "dish" and not db["menu_items"].find_one({"_id": str(dish_id or "")}, {"_id": 1}):
        raise BannerError("Choose the dish this banner opens.")
    data = _photo(photo) if photo else None                         # checked before anything is written
    key = old["_id"] if old else secrets.token_hex(6)
    doc = {"title": name, "text": clean(text, 80) or None, "link": {"kind": kind, "id": str(dish_id) if kind == "dish" else None},
           "branch_ids": list(branch_ids), "on": bool(on), "until": until or None, "updated_at": iso(now), "updated_by": by,
           "sort": (old or {}).get("sort", iso(now))}
    if data:
        db[PHOTOS].replace_one({"_id": key}, {"_id": key, "data": Binary(data)}, upsert=True)
        doc["photo_at"] = int(now.timestamp())
    db[COLLECTION].update_one({"_id": key}, {"$set": doc}, upsert=True)
    activity.log(db, "banner.saved", by=by, ref=key, now=now, detail=f"{name}: {'on' if on else 'off'}" + (", new photo" if data else ""))
    return get(db, key)


def delete(db, banner_id: str, *, by: str) -> None:
    doc = get(db, banner_id)
    db[COLLECTION].delete_one({"_id": doc["_id"]})
    db[PHOTOS].delete_one({"_id": doc["_id"]})
    activity.log(db, "banner.deleted", by=by, ref=doc["_id"], detail=doc["title"])


def photo(db, banner_id: str) -> bytes | None:
    doc = db[PHOTOS].find_one({"_id": str(banner_id)})
    return bytes(doc["data"]) if doc else None


def photo_url(doc: dict) -> str:
    return f"/chat/banners/{doc['_id']}/photo?v={doc.get('photo_at', 0)}"      # a new photo = a new address: no old copy is shown


def for_customers(db, catalog, branch_id: str | None, now) -> list:
    """What the app shows, in order. Without a branch: only the banners for every branch."""
    found, today = [], now.date().isoformat()
    for b in rows(db, branch_id) if branch_id else db[COLLECTION].find({"branch_ids": []}).sort([("sort", 1), ("_id", 1)]):
        if not b["on"] or (b.get("until") and b["until"] < today):
            continue
        open_ = {"kind": b["link"]["kind"]}
        if open_["kind"] == "dish":
            item = catalog.get(b["link"]["id"])
            here = [x for x in (item or {}).get("branches") or [] if not branch_id or x["branch_id"] == branch_id]
            if not item or menu_settings.is_coming_soon(item) or not any(x.get("enabled_for_order") == "Yes" for x in here):
                continue
            open_["category"] = next((c["category_name"] for c in catalog.categories() if c["category_id"] == item.get("category_id")), None)
        found.append({"id": b["_id"], "title": b["title"], "text": b.get("text"), "image": photo_url(b), "open": open_})
    if menu_settings.show_deal_banners(db) and branch_id:
        for d in [d for d in deals.list_for_branch(db, catalog, catalog.branch(branch_id), now) if d["can_order"]][:MAX_DEALS]:
            found.append({"id": d["deal_id"], "title": d["name"], "text": ", ".join(d["includes"])[:80] or None, "price_pkr": d["price_pkr"],
                          "saving_pkr": max(0, d["saving_pkr"] or 0), "image": None, "open": {"kind": "deals"}})
    return found
