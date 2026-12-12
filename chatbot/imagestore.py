"""
Read-only access to the dish pictures stored in MongoDB (collection `menu_images`, one document per dish, _id = menu_id).

Pictures are small WebP files (about 30-60 KB), stored as binary inside the document. The chat app only ever READS them, so the
limited Atlas user needs no extra permission. Every method is safe to call when the collection is empty or the database is down:
the chat then simply shows no picture.
"""
import logging
from collections import OrderedDict

from app import config

log = logging.getLogger(__name__)


class ImageStore:
    def __init__(self, db, cache_size: int = 64):
        self.col = db[config.IMAGE_COLLECTION]
        self._cache: OrderedDict = OrderedDict()
        self._cache_size = cache_size

    def count(self) -> int | None:
        """How many dishes have a picture (None if the database could not be asked). Used for the owner's hint."""
        try:
            return self.col.estimated_document_count()
        except Exception as exc:
            log.warning("Could not count pictures: %s", exc)
            return None

    def ids(self) -> set:
        """The menu_ids that have a picture (empty when unknown). Lets the app API send picture links only where one exists."""
        try:
            return {d["_id"] for d in self.col.find({}, {"_id": 1})}
        except Exception as exc:
            log.warning("Could not list pictures: %s", exc)
            return set()

    def get(self, menu_id: str) -> bytes | None:
        """The picture's bytes, or None. Never raises."""
        if menu_id in self._cache:
            self._cache.move_to_end(menu_id)
            return self._cache[menu_id]
        try:
            doc = self.col.find_one({"_id": menu_id}, {"data": 1})
        except Exception as exc:                                    # database hiccup: no picture, but the chat goes on
            log.warning("Could not read picture for %s: %s", menu_id, exc)
            return None
        data = bytes(doc["data"]) if doc and doc.get("data") else None
        if data is not None:
            self._cache[menu_id] = data
            while len(self._cache) > self._cache_size:
                self._cache.popitem(last=False)
        return data
