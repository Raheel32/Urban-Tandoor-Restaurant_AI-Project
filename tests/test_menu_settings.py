"""Staff app -> Menu: show or hide the "Coming soon" dishes everywhere customers look (docs/MENU.md)."""
from app import activity, menu_settings as mnu
from chatbot import cards
from chatbot.catalog import Catalog
from chatbot.tools import ToolBox
from tests.staffkit import go, open_staff_app, screens

PECHS = "UTG-KHI-001"


def _statuses(db, branch=None):
    return {i["status"] for s in cards.menu_sections(Catalog(db), db, branch) for i in s["items"]}


def _a_draft(db):
    return next(i for i in Catalog(db).items() if mnu.is_coming_soon(i))


def test_coming_soon_dishes_are_shown_until_staff_hide_them(db):
    assert mnu.show_coming_soon(db) is True                                      # the starting value
    assert "DISABLED" in _statuses(db) and "DISABLED" in _statuses(db, PECHS)
    every = sum(len(s["items"]) for s in cards.menu_sections(Catalog(db), db, PECHS))

    assert mnu.set_show_coming_soon(db, False, by="Asif") is False
    assert mnu.show_coming_soon(db) is False
    assert "DISABLED" not in _statuses(db) and "DISABLED" not in _statuses(db, PECHS)
    pechs = cards.menu_sections(Catalog(db), db, PECHS)
    assert 0 < sum(len(s["items"]) for s in pechs) < every and all(s["items"] for s in pechs)   # no empty categories
    assert any(i["can_add"] for s in pechs for i in s["items"])                  # orderable dishes are still there
    log = db[activity.ACTIVITY].find_one({"action": "menu.settings"})
    assert log["by"] == "Asif" and "hidden" in log["detail"]

    mnu.set_show_coming_soon(db, True, by="Asif")                                # nothing was deleted
    assert sum(len(s["items"]) for s in cards.menu_sections(Catalog(db), db, PECHS)) == every


def test_the_ai_does_not_find_hidden_dishes(db):
    draft = _a_draft(db)
    tb = ToolBox(db)
    found = tb.call("search_menu", {"query": draft["item_name"]})
    assert draft["menu_id"] in str(found)

    mnu.set_show_coming_soon(db, False, by="Asif")
    tb = ToolBox(db)                                                              # a new chat turn: fresh cache
    found = tb.call("search_menu", {"query": draft["item_name"]})
    assert draft["menu_id"] not in str(found)
    assert draft["menu_id"] not in str(tb.call("search_menu", {}))
    details = tb.call("check_availability", {"menu_id": draft["menu_id"]})
    assert "error" in details and "not found" in details["error"]


def test_the_customer_menu_api_follows_the_switch(client, db):
    assert "Coming soon" in str(client.get("/chat/menu").json())
    mnu.set_show_coming_soon(db, False, by="Asif")                                # each request reads it fresh
    menu = client.get("/chat/menu", params={"branch": "PECHS"}).json()
    assert all(i["status"] != "DISABLED" for s in menu["sections"] for i in s["items"])


def test_staff_switch_on_the_menu_screen(monkeypatch, db):
    at = go(open_staff_app(monkeypatch, db), "Menu")
    assert not at.exception
    switch = at.toggle(key="menu_show_soon")
    assert switch.value is True
    switch.set_value(False).run()
    assert not at.exception and mnu.show_coming_soon(db) is False
    assert at.toggle(key="menu_show_soon").value is False
    assert any("hidden from customers" in s.value for s in at.success)
    at.toggle(key="menu_show_soon").set_value(True).run()
    assert mnu.show_coming_soon(db) is True


def test_only_store_managers_see_the_menu_screen(monkeypatch, db):
    assert "Menu" in screens(open_staff_app(monkeypatch, db, username="mgr", name="Sana", role="manager"))
    assert "Menu" not in screens(open_staff_app(monkeypatch, db, username="cash", name="Ali", role="cashier"))


def test_health_answers_uptime_monitors(client):
    assert client.get("/health").status_code == 200
    assert client.head("/health").status_code == 200                               # UptimeRobot's short check
