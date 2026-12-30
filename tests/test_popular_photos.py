"""What "Popular right now" shows, and a photo for every dish from the dashboard."""
import base64
import io
import re
from pathlib import Path

from PIL import Image

from chatbot.imagestore import OUR_PHOTOS
from tests.test_dash import PECHS, As, admin     # noqa: F401
from tests.test_staff_orders_raast import new


def names(client, branch=PECHS):
    menu = client.get("/chat/menu", params={"branch": branch} if branch else {}).json()
    dish = {i["menu_id"]: (s["category"], i["name"]) for s in menu["sections"] for i in s["items"]}
    return [dish[m] for m in menu["popular"]]


def test_popular_leads_with_karahi_biryani_and_kabab(client, db, admin):          # noqa: F811
    admin.do("day.start", opening_float=0)
    shake = next(i["_id"] for i in db["menu_items"].find({"category": "Beverages", "catalog_status": "Active"}))
    for _ in range(3):
        assert new(admin, items=[{"menu_id": shake, "quantity": 5}]).status_code == 200                # the drink sells best by far
    for branch in (PECHS, None):
        found = names(client, branch)
        assert [w for (_, n), w in zip(found, ("Karahi", "Biryani", "Kabab")) if w in n] == ["Karahi", "Biryani", "Kabab"]
        assert len(found) == 4 and not any(c in ("Beverages", "Desserts", "Breakfast") for c, _ in found)


def test_popular_with_nothing_but_drinks_is_not_empty(db):
    from chatbot import suggest
    row = {"menu_id": "D1", "name": "Tea", "can_add": True, "status": "AVAILABLE"}
    assert suggest.popular(db, [{"category": "Beverages", "items": [row]}], PECHS) == ["D1"]


def photo(colour, size=(2000, 1500)):
    out = io.BytesIO()
    Image.new("RGB", size, colour).save(out, "JPEG")
    return "data:image/jpeg;base64," + base64.b64encode(out.getvalue()).decode()


def test_a_photo_for_a_dish_of_the_original_menu(client, db, admin):             # noqa: F811
    db["menu_images"].insert_one({"_id": "MENU028", "data": b"RIFF\x00\x00\x00\x00WEBPcard", "source": "placeholder"})
    row = lambda: next(d for d in admin.get("menu").json()["dishes"] if d["id"] == "MENU028")          # noqa: E731
    assert row()["real_photo"] is False
    assert As(client, db, "waiter").do("dish.photo", id="MENU028", image=photo("orange")).status_code == 403
    assert admin.do("dish.photo", id="MENU028").status_code >= 400
    assert admin.do("dish.photo", id="MENU028", image="data:image/png;base64,aGVsbG8=").status_code == 422
    assert admin.do("dish.photo", id="MENU028", image=photo("orange")).status_code == 200
    assert row()["real_photo"] is True and "?v=" in row()["image"]                                     # a new link: no old picture from the phone's memory
    assert client.get(row()["image"]).headers["content-type"] == "image/webp"
    assert db["menu_images"].find_one({"_id": "MENU028"})["source"] == "upload"


def test_the_list_of_built_in_photos_is_the_same_everywhere():
    app = set(re.findall(r'"([a-z ]+)"', Path("web/src/photos.js").read_text(encoding="utf-8").split("FILES = [")[1].split("]")[0]))
    site = set(re.findall(r'"([a-z ]+)": "/dishes/', Path("site/src/content.js").read_text(encoding="utf-8")))
    assert app == site == OUR_PHOTOS
