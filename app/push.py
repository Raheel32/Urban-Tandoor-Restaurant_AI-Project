"""
MESSAGES ON THE CUSTOMER'S PHONE about their order, also when the app is closed (docs/NOTIFICATIONS.md).

    order screen: "Khabar is phone par" ──► the browser asks for permission ──► its push address is kept with THIS order
    staff press Ready ──► order_changed() ──► the phone maker's push service (Google, Apple, Mozilla) ──► the phone

* Web Push: free, no account needed. The key pair that signs the messages is made once and kept in the database.
* The message holds only the order number and one sentence: no name, address or price. It is encrypted for that phone.
* Addresses are accepted only for the real push services. Otherwise somebody could make our server call any address.
* Android and computers: any modern browser. iPhone: only after "Add to Home Screen" (Apple's rule).
* It runs in the background and may fail: an order never waits for it.

    push_keys   {_id: "vapid", private, public}           push_subs   {_id, order_no, sub, expires_at (a Date: MongoDB deletes it)}
"""
import base64
import hashlib
import json
import logging
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta, timezone
from urllib.parse import urlsplit

from pymongo.errors import DuplicateKeyError

from chatbot.clock import now_pkt
from . import config

log = logging.getLogger(__name__)
KEYS, SUBS, KEEP_DAYS, MOST_PER_ORDER = "push_keys", "push_subs", 2, 5
HOSTS = ("fcm.googleapis.com", "updates.push.services.mozilla.com", "web.push.apple.com")
HOST_ENDS = (".push.apple.com", ".notify.windows.com", ".push.services.mozilla.com")
SAY = {"CONFIRMED": "Order accept ho gaya. Khana ban raha hai.", "OUT_FOR_DELIVERY": "Rider aap ka order le kar nikal gaya hai.",
       "REJECTED": "Maazrat, restaurant yeh order nahi le saka. Tafseel app mein dekhein.", "CANCELLED": "Yeh order cancel ho gaya hai. Tafseel app mein dekhein."}
READY = {"pickup": "Aap ka order tayyar hai. Aa kar le jayein!", "dine_in": "Aap ka khana tayyar hai.", "delivery": "Khana tayyar hai, rider jald nikle ga."}
_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="push")


class PushError(Exception):
    def __init__(self, message: str, status: int = 422):
        super().__init__(message)
        self.status = status


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def _keys(db) -> dict:
    doc = db[KEYS].find_one({"_id": "vapid"})
    if doc:
        return doc
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
    key = ec.generate_private_key(ec.SECP256R1())
    doc = {"_id": "vapid", "private": _b64(key.private_numbers().private_value.to_bytes(32, "big")),
           "public": _b64(key.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint))}
    try:
        db[KEYS].insert_one(doc)
    except DuplicateKeyError:                                      # two servers started together: the first pair counts
        pass
    return db[KEYS].find_one({"_id": "vapid"})


def public_key(db) -> str:
    return _keys(db)["public"]


def subscribe(db, order_no: str, sub: dict, now_fn=now_pkt) -> None:
    try:
        url = urlsplit(str(sub.get("endpoint") or ""))
        host, port = url.hostname or "", url.port
    except ValueError:
        host, port, url = "", None, None
    if not url or url.scheme != "https" or port not in (None, 443) or url.username or not (host in HOSTS or host.endswith(HOST_ENDS)):
        raise PushError("This browser cannot receive messages from us.")
    if not all(re.fullmatch(r"[A-Za-z0-9_=-]{16,200}", str(sub.get(k) or "")) for k in ("p256dh", "auth")):
        raise PushError("This browser cannot receive messages from us.")
    key = f"{order_no}:{hashlib.sha256(sub['endpoint'].encode()).hexdigest()[:24]}"
    if not db[SUBS].find_one({"_id": key}, {"_id": 1}) and db[SUBS].count_documents({"order_no": order_no}) >= MOST_PER_ORDER:
        raise PushError("Messages for this order already go to enough phones.", 409)
    db[SUBS].update_one({"_id": key}, {"$set": {"order_no": order_no, "sub": {"endpoint": sub["endpoint"], "keys": {"p256dh": sub["p256dh"], "auth": sub["auth"]}},
                                                "expires_at": now_fn().astimezone(timezone.utc) + timedelta(days=KEEP_DAYS)}}, upsert=True)


def order_changed(db, order: dict, status: str) -> None:
    """Called after an order's status changed. Returns at once; never raises."""
    try:
        words = READY.get(order["order_type"]) if status == "READY" else SAY.get(status)
        if not words:
            return
        subs = list(db[SUBS].find({"order_no": order["order_no"]}))
        if subs:
            data = json.dumps({"title": f"Urban Tandoor · {order['order_no']}", "body": words, "url": f"/#/order/{order['order_no']}", "tag": order["order_no"]})
            _pool.submit(_send_all, db, subs, data)
    except Exception:
        log.exception("push messages for %s failed", order.get("order_no"))


def _send_all(db, subs: list, data: str) -> None:
    for s in subs:
        try:
            if _send(db, s["sub"], data) in (404, 410):              # the customer switched it off or removed the app
                db[SUBS].delete_one({"_id": s["_id"]})
        except Exception as exc:                                    # without the address: it works like a key to that phone
            log.warning("push message for %s failed: %s", s["order_no"], type(exc).__name__)


def _send(db, sub: dict, data: str) -> int:
    from pywebpush import WebPushException, webpush
    home = config.CUSTOMER_APP_URL if config.CUSTOMER_APP_URL.startswith("https://") else "https://example.com"      # who sends it: must be https
    try:
        webpush(subscription_info=sub, data=data, vapid_private_key=_keys(db)["private"], vapid_claims={"sub": home}, ttl=3600, timeout=10)
        return 201
    except WebPushException as exc:
        if exc.response is None:
            raise
        return exc.response.status_code
