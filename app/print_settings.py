"""PRINT SETTINGS per branch (docs/PRINTING.md): managers change them on the staff page's "Printing" screen.

    paper_mm            80 or 58 (the roll in the printer)
    kitchen_copies      1-3 kitchen tickets per order (per station)
    bill_copies         1-2 bills
    auto_print_kitchen  kitchen screens print every accepted order by themselves (on unless switched off; a screen can still
                        switch it off)
    direct_to_kitchen   orders of known customers go to the kitchen without "Accept" (app/orders.py goes_direct)
    menu_qr             a paid bill gets a QR code that opens the ordering app ("order again from home")
    auto_print_bill     the bill prints by itself when it is fully paid
    name, address, phone, ntn, footer     the text at the top and bottom of the customer's bill
    logo                a small black-and-white picture at the top of the bill (stored as PNG in the database)
    stations            e.g. [{"name": "BBQ", "categories": ["BBQ"]}, {"name": "Counter", "categories": ["Beverages",
                        "Desserts"]}]. A dish goes to the station of its menu category; everything else goes to "Kitchen".

Nothing set = the old behaviour: PRINT_PAPER_MM from .env, one ticket, no logo, one "Kitchen" station.
"""
import base64
import io
import re

from . import activity, config
from .common import clean, iso

PRINT_SETTINGS = "print_settings"
MAIN_STATION = "Kitchen"
MAX_STATIONS = 6
LOGO_MAX_BYTES = 3 * 1024 * 1024                 # the uploaded file
LOGO_WIDTH_PX = 384                               # 48 mm at 203 dpi: the width of a typical thermal print head (58 mm)
TEXT_FIELDS = {"name": 40, "address": 80, "phone": 30, "ntn": 30, "footer": 80}


class PrintSettingsError(ValueError):
    pass


def defaults() -> dict:
    return {"paper_mm": config.PRINT_PAPER_MM, "kitchen_copies": 1, "bill_copies": 1, "auto_print_kitchen": True,
            "direct_to_kitchen": config.ORDER_KNOWN_DIRECT,
            "auto_print_bill": False, "menu_qr": False, "name": "URBAN TANDOOR & GRILL", "address": "", "phone": config.RESTAURANT_PHONE or "",
            "ntn": "", "footer": "Thank you! Shukriya!", "logo": None, "stations": []}


def get(db, branch_id: str | None) -> dict:
    """The branch's settings, with defaults for anything not set."""
    saved = (db[PRINT_SETTINGS].find_one({"_id": branch_id}) if branch_id else None) or {}
    out = defaults()
    out.update({k: v for k, v in saved.items() if k in out})
    if not saved.get("auto_print_chosen"):                 # saved when "off" was only the start value, not somebody's choice
        out["auto_print_kitchen"] = True
    out["branch_id"] = branch_id
    out["updated_at"], out["updated_by"] = saved.get("updated_at"), saved.get("updated_by")
    return out


def _int(value, low, high, label) -> int:
    try:
        n = int(value)
    except (TypeError, ValueError):
        raise PrintSettingsError(f"{label} must be a number.")
    if not low <= n <= high:
        raise PrintSettingsError(f"{label} must be between {low} and {high}.")
    return n


def clean_stations(stations, known_categories=None) -> list:
    """Checks the station list: names unique and not "Kitchen", each category in one station only."""
    out, names, used = [], set(), {}
    for s in stations or []:
        name = clean((s or {}).get("name"), 24)
        cats = [c for c in dict.fromkeys(clean(c, 60) for c in (s.get("categories") or [])) if c]
        if not name and not cats:
            continue                                          # an empty row in the editor
        if not name:
            raise PrintSettingsError("Every station needs a name.")
        if name.lower() == MAIN_STATION.lower():
            raise PrintSettingsError(f'"{MAIN_STATION}" is the main station (everything else); choose another name.')
        if name.lower() in names:
            raise PrintSettingsError(f'Two stations are called "{name}".')
        if not cats:
            raise PrintSettingsError(f'Station "{name}" needs at least one menu category.')
        for c in cats:
            if known_categories is not None and c not in known_categories:
                raise PrintSettingsError(f'"{c}" is not a menu category.')
            if c in used:
                raise PrintSettingsError(f'"{c}" is in both "{used[c]}" and "{name}". A category prints at one station.')
            used[c] = name
        names.add(name.lower())
        out.append({"name": name, "categories": cats})
    if len(out) > MAX_STATIONS:
        raise PrintSettingsError(f"At most {MAX_STATIONS} stations.")
    return out


def save(db, branch_id: str, changes: dict, *, by: str, known_categories=None, now=None) -> dict:
    """Save some settings for one branch (only the keys given). Every change is written to the activity log."""
    if not branch_id:
        raise PrintSettingsError("Choose a branch first.")
    upd = {}
    for key, value in (changes or {}).items():
        if key == "paper_mm":
            if int(value) not in (58, 80):
                raise PrintSettingsError("Paper width must be 80 or 58 mm.")
            upd[key] = int(value)
        elif key == "kitchen_copies":
            upd[key] = _int(value, 1, 3, "Kitchen copies")
        elif key == "bill_copies":
            upd[key] = _int(value, 1, 2, "Bill copies")
        elif key in ("auto_print_kitchen", "auto_print_bill", "menu_qr", "direct_to_kitchen"):
            upd[key] = bool(value)
            if key == "auto_print_kitchen":
                upd["auto_print_chosen"] = True
        elif key in TEXT_FIELDS:
            upd[key] = clean(value, TEXT_FIELDS[key]) or ""
        elif key == "stations":
            upd[key] = clean_stations(value, known_categories)
        elif key == "logo":
            upd[key] = value                                  # made by prepare_logo() (or None to remove it)
        else:
            raise PrintSettingsError(f"Unknown setting {key!r}.")
    if not upd:
        return get(db, branch_id)
    from chatbot.clock import now_pkt
    when = now or now_pkt()
    upd.update({"updated_at": iso(when), "updated_by": by})
    db[PRINT_SETTINGS].update_one({"_id": branch_id}, {"$set": upd}, upsert=True)
    what = ", ".join(sorted(k for k in upd if k not in ("updated_at", "updated_by", "auto_print_chosen")))
    activity.log(db, "print.settings", by=by, branch_id=branch_id, ref=branch_id, detail=f"Printing settings: {what}",
                 now=when)
    return get(db, branch_id)


def prepare_logo(data: bytes) -> dict:
    """An uploaded picture -> a small black-and-white PNG for thermal paper: {"png_b64", "width", "height"}."""
    if not data:
        raise PrintSettingsError("The picture is empty.")
    if len(data) > LOGO_MAX_BYTES:
        raise PrintSettingsError("The picture is too big (3 MB at most).")
    try:
        from PIL import Image, ImageOps
        img = Image.open(io.BytesIO(data))
        img.load()
    except Exception:
        raise PrintSettingsError("This is not a picture the app can read (use PNG or JPG).")
    if img.mode in ("RGBA", "LA", "P"):
        img = img.convert("RGBA")
        white = Image.new("RGBA", img.size, (255, 255, 255, 255))
        img = Image.alpha_composite(white, img)            # transparent parts become white paper
    img = ImageOps.grayscale(img)
    bbox = ImageOps.invert(img).getbbox()                    # cut away empty white edges
    if bbox:
        img = img.crop(bbox)
    if img.width > LOGO_WIDTH_PX:
        img = img.resize((LOGO_WIDTH_PX, max(1, round(img.height * LOGO_WIDTH_PX / img.width))))
    if img.height > LOGO_WIDTH_PX:
        img = img.resize((max(1, round(img.width * LOGO_WIDTH_PX / img.height)), LOGO_WIDTH_PX))
    img = img.convert("1")                                   # pure black and white (dithered), like the printer prints
    out = io.BytesIO()
    img.save(out, format="PNG", optimize=True)
    return {"png_b64": base64.b64encode(out.getvalue()).decode(), "width": img.width, "height": img.height}


def station_of(category: str | None, settings: dict) -> str:
    for s in settings.get("stations") or []:
        if category and category in s["categories"]:
            return s["name"]
    return MAIN_STATION


def station_names(settings: dict) -> list:
    return [MAIN_STATION] + [s["name"] for s in settings.get("stations") or []]


def slug(name: str) -> str:
    """A station name as a database key ("Tandoor & BBQ" -> "tandoor_bbq")."""
    return re.sub(r"[^a-z0-9]+", "_", (name or "").lower()).strip("_") or "kitchen"
