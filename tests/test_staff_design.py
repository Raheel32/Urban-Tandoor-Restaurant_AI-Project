"""The staff app's frame (docs/STAFF_DESIGN.md): grouped menu, Home page, page header, tabs on the long screens."""
from tests.staffkit import go, open_staff_app, screens


def _buttons(at) -> set:
    return {b.key for b in at.button if b.key}


def test_home_is_the_first_screen(monkeypatch, db):
    monkeypatch.setenv("STAFF_START_SCREEN", "Home")
    at = open_staff_app(monkeypatch, db)
    assert not at.exception
    assert at.session_state["view"] == "Home"
    keys = _buttons(at)
    assert "home_open_New orders" in keys and "home_open_Bills" in keys      # admin sees every card
    assert {"home_go_" + v for v in screens(at)} <= keys                     # and every screen in "Go to"


def test_home_shows_only_what_the_role_may_open(monkeypatch, db):
    monkeypatch.setenv("STAFF_START_SCREEN", "Home")
    at = open_staff_app(monkeypatch, db, username="cook", name="Kamran", role="kitchen")
    assert not at.exception
    keys = _buttons(at)
    assert "home_open_Kitchen" in keys
    assert "home_open_Bills" not in keys and "home_open_New orders" not in keys
    assert not [k for k in keys if k.startswith("home_go_Staff")]


def test_menu_button_opens_the_screen(monkeypatch, db):
    at = open_staff_app(monkeypatch, db)
    menu = {b.key for b in at.sidebar.button if b.key and b.key.startswith("nav_")}
    assert {"nav_Home"} | {f"nav_{v}" for v in screens(at)} == menu
    at.sidebar.button(key="nav_Bills").click().run()
    assert not at.exception and at.session_state["view"] == "Bills"
    assert at.sidebar.button(key="nav_Bills").proto.type == "primary"        # the open screen is highlighted
    at.button(key="nav_Home").click().run()
    assert at.session_state["view"] == "Home"


def test_open_button_on_a_home_card(monkeypatch, db):
    monkeypatch.setenv("STAFF_START_SCREEN", "Home")
    at = open_staff_app(monkeypatch, db)
    at.button(key="home_open_Stock").click().run()
    assert not at.exception and at.session_state["view"] == "Stock"


def test_screen_not_allowed_falls_back(monkeypatch, db):
    at = open_staff_app(monkeypatch, db, username="cook", name="Kamran", role="kitchen")
    at = go(at, "Bills")                                                      # e.g. a stale session value
    assert not at.exception and at.session_state["view"] == screens(at)[0]


def test_long_screens_use_tabs(monkeypatch, db):
    at = go(open_staff_app(monkeypatch, db), "Printing")
    assert not at.exception
    assert [t.label for t in at.tabs] == ["📄 Paper and copies", "🧾 On the bill", "🍳 Kitchen stations",
                                         "🖨 Test and preview"]
    assert at.button(key="pr_save") and at.button(key="pr_test_k")           # every tab's controls are there
    at = go(at, "Staff")
    assert not at.exception and at.tabs[0].label.startswith("👥 People") and at.tabs[1].label == "🔐 Roles and permissions"


def test_every_screen_opens(monkeypatch, db):
    at = open_staff_app(monkeypatch, db)
    for view in ["Home"] + screens(at):
        if view == "Ask AI":
            continue                                                          # needs Gemini; covered in test_assistant
        at = go(at, view)
        assert not at.exception, view
