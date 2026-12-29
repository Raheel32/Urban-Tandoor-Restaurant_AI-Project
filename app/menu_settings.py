"""
MENU SETTINGS (staff app -> Store settings -> Menu; docs/MENU.md).

The first switch: are the dishes that cannot be ordered yet ("Coming soon") shown to customers?
    on  (the default) - the website, the app and WhatsApp list them as "Coming soon", and the AI may describe them
    off              - customers don't see them anywhere: not on the website, not in the app or WhatsApp menu, and the
                       AI's menu search doesn't find them. Nothing is deleted: switch it on again and they are back.

A second switch (on the Ratings screen, docs/RATINGS.md): do customers see the dishes' average stars?

    menu_settings   one document, _id "menu": {show_coming_soon, show_ratings, updated_at, updated_by}

A dish is "coming soon" while its catalog_status is not Active (a draft that is still being set up). The menu cards
also call a dish "Coming soon" when one branch has not switched it on yet (enabled_for_order); the switch hides those
too, in that branch's menu.
"""
from chatbot.clock import now_pkt
from . import activity, config

COLLECTION = "menu_settings"
DOC_ID = "menu"


def is_coming_soon(item: dict) -> bool:
    """A draft dish: on the menu list, but not ready to be sold yet."""
    return str(item.get("catalog_status") or "Active") != "Active"


HIDDEN = "Hidden"


def is_hidden(item: dict) -> bool:
    """A new dish that was typed in but not switched on yet: nobody but staff sees it, also not as "Coming soon"."""
    return item.get("catalog_status") == HIDDEN


def _get(db, key: str, default: bool) -> bool:
    return bool((db[COLLECTION].find_one({"_id": DOC_ID}) or {}).get(key, default))


def _set(db, key: str, value: bool, *, by: str, detail: str) -> bool:
    db[COLLECTION].update_one({"_id": DOC_ID}, {"$set": {key: value, "updated_by": by,
                                                         "updated_at": now_pkt().isoformat(timespec="seconds")}},
                              upsert=True)
    activity.log(db, "menu.settings", by=by, ref=DOC_ID, detail=detail)
    return value


def show_coming_soon(db) -> bool:
    return _get(db, "show_coming_soon", config.MENU_SHOW_COMING_SOON)


def set_show_coming_soon(db, show: bool, *, by: str) -> bool:
    show = bool(show)
    return _set(db, "show_coming_soon", show, by=by,
                detail="Coming-soon dishes: " + ("shown to customers" if show else "hidden from customers"))


def show_deal_banners(db) -> bool:
    return _get(db, "show_deal_banners", True)


def set_show_deal_banners(db, show: bool, *, by: str) -> bool:
    show = bool(show)
    return _set(db, "show_deal_banners", show, by=by, detail="Deals in the app's banners: " + ("on" if show else "off"))


def show_ratings(db) -> bool:
    return _get(db, "show_ratings", True)


def set_show_ratings(db, show: bool, *, by: str) -> bool:
    show = bool(show)
    return _set(db, "show_ratings", show, by=by,
                detail="Dish stars: " + ("shown to customers" if show else "hidden from customers"))
