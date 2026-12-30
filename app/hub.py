"""
THE COUNTER STAND AND THE HUB PAGE (docs/HUB.md): one QR code on the counter opens one page with everything a guest wants.

    printed stand ──scan──► #/hub/<code> ──► stamp card · menu · book a table · guest Wi-Fi · suggestion box · Google review

    hub     one document per branch: {_id: branch_id, code, wifi_on, wifi_name, wifi_password, instagram, google_review}

* The code only says WHICH counter was scanned. It never changes, so the stand is printed once.
* The Wi-Fi password is shown only to somebody who has the code of the stand. The page without a code (#/hub), which anybody
  on the internet can open, never has it. Use a GUEST network all the same: every guest can pass the password on.
* The review link is shown to EVERY guest in the same way and never with a reward: Google forbids both paying for reviews and
  asking only happy guests.
"""
import re
import secrets
from urllib.parse import urlparse

from pymongo import ReturnDocument

from chatbot.clock import now_pkt
from . import activity, config
from .common import iso

HUB = "hub"
CODE_RE = re.compile(r"^[\w-]{8,40}$")
HANDLE_RE = re.compile(r"^[A-Za-z0-9._]{1,30}$")
GOOGLE_HOSTS = {"g.page", "maps.app.goo.gl", "goo.gl", "search.google.com", "www.google.com", "google.com", "maps.google.com",
                "www.google.com.pk", "google.com.pk", "share.google"}


class HubError(Exception):
    def __init__(self, message: str, status: int = 422):
        super().__init__(message)
        self.status = status


def get(db, branch_id: str) -> dict:
    """The stand of a branch; its code is made the first time it is needed."""
    return db[HUB].find_one({"_id": branch_id}) or db[HUB].find_one_and_update(
        {"_id": branch_id}, {"$setOnInsert": {"code": secrets.token_urlsafe(9), "wifi_on": False}},
        upsert=True, return_document=ReturnDocument.AFTER)


def by_code(db, code) -> dict | None:
    return db[HUB].find_one({"code": str(code)}) if CODE_RE.match(str(code or "")) else None


def link(doc: dict) -> str:
    return f"{config.CUSTOMER_APP_URL}/#/hub/{doc['code']}"


# ---------------------------------------------------------------- what staff type (Store settings > QR stand)
def _instagram(text) -> str | None:
    """'@urban.tandoor' or the address of the profile -> the address. Nothing else may be opened from the page."""
    given = str(text or "").strip()
    if not given:
        return None
    if "/" in given:
        url = urlparse(given if "://" in given else f"https://{given}")
        if (url.hostname or "").lower() not in ("instagram.com", "www.instagram.com"):
            raise HubError("Instagram: type the name, for example @urbantandoor.")
        given = url.path.strip("/").split("/")[0]
    name = given.lstrip("@")
    if not HANDLE_RE.match(name):
        raise HubError("Instagram: type the name, for example @urbantandoor.")
    return f"https://www.instagram.com/{name}/"


def _google(text) -> str | None:
    given = str(text or "").strip()
    if not given:
        return None
    url = urlparse(given)
    if url.scheme != "https" or (url.hostname or "").lower() not in GOOGLE_HOSTS or len(given) > 500:
        raise HubError('Google review: paste the link from Google Business Profile > "Ask for reviews". It starts with https://.')
    return given


def save(db, branch_id: str, *, wifi_on, wifi_name, wifi_password, instagram, google_review, by: str, now_fn=now_pkt) -> dict:
    # not clean(): two spaces in a password are two spaces
    name, password = str(wifi_name or "").strip(), str(wifi_password or "").strip()
    if len(name.encode()) > 32:
        raise HubError("The Wi-Fi name is too long (32 letters at most).")
    if password and not 8 <= len(password) <= 63:
        raise HubError("A Wi-Fi password has 8 to 63 characters. Leave it empty when the network has none.")
    if any(ord(ch) < 32 for ch in name + password):
        raise HubError("The Wi-Fi name and password must be on one line.")
    if wifi_on and not name:
        raise HubError("Type the Wi-Fi name first.")
    doc = {"wifi_on": bool(wifi_on), "wifi_name": name or None, "wifi_password": password or None,
           "instagram": _instagram(instagram), "google_review": _google(google_review)}
    get(db, branch_id)                                       # the code exists before anything is saved next to it
    now = now_fn()
    db[HUB].update_one({"_id": branch_id}, {"$set": {**doc, "updated_at": iso(now), "updated_by": by}})
    activity.log(db, "hub.saved", by=by, branch_id=branch_id, ref=branch_id, now=now,       # never the password
                 detail=f"QR stand: Wi-Fi {'shown' if doc['wifi_on'] else 'not shown'}, Instagram {'yes' if doc['instagram'] else 'no'}, "
                        f"Google review {'yes' if doc['google_review'] else 'no'}")
    return get(db, branch_id)


# ---------------------------------------------------------------- what the guest sees
def for_customers(db, code=None) -> dict:
    """The page of the scanned stand. Without a code, or with one we don't know: the page still works, without the Wi-Fi."""
    doc = by_code(db, code)
    if doc is None:
        any_ = db[HUB].find_one({"instagram": {"$nin": [None, ""]}}, {"instagram": 1}) or {}
        return {"branch": None, "wifi": None, "instagram": any_.get("instagram"), "google_review": None}
    branch = db["branches"].find_one({"_id": doc["_id"]}, {"branch_name": 1}) or {}
    wifi = {"name": doc["wifi_name"], "password": doc.get("wifi_password")} if doc.get("wifi_on") and doc.get("wifi_name") else None
    return {"branch": {"id": doc["_id"], "name": branch.get("branch_name")}, "wifi": wifi,
            "instagram": doc.get("instagram"), "google_review": doc.get("google_review")}
