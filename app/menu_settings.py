"""
MENU SETTINGS (staff app -> Store settings -> Menu; docs/MENU.md).

For now one switch: are the dishes that cannot be ordered yet ("Coming soon") shown to customers?
    on  (the default) - the website, the app and WhatsApp list them as "Coming soon", and the AI may describe them
    off              - customers don't see them anywhere: not on the website, not in the app or WhatsApp menu, and the
                       AI's menu search doesn't find them. Nothing is deleted: switch it on again and they are back.

    menu_settings   one document, _id "menu": {show_coming_soon, updated_at, updated_by}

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


def show_coming_soon(db) -> bool:
    doc = db[COLLECTION].find_one({"_id": DOC_ID}) or {}
    return bool(doc.get("show_coming_soon", config.MENU_SHOW_COMING_SOON))


def set_show_coming_soon(db, show: bool, *, by: str) -> bool:
    show = bool(show)
    db[COLLECTION].update_one({"_id": DOC_ID}, {"$set": {"show_coming_soon": show, "updated_by": by,
                                                         "updated_at": now_pkt().isoformat(timespec="seconds")}},
                              upsert=True)
    activity.log(db, "menu.settings", by=by, ref=DOC_ID,
                 detail="Coming-soon dishes: " + ("shown to customers" if show else "hidden from customers"))
    return show
