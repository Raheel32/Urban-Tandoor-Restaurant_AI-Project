"""Helpers for staff-app tests: create a staff account and open the app already logged in as that person."""
import time
from pathlib import Path

from app import config
from app import staff as stf

ROOT = Path(__file__).resolve().parents[1]
PIN = "2468"


def make_user(db, username="admin", name="Test Admin", role="admin", branch_ids=None, pin=PIN) -> dict:
    return stf.get_user(db, username) or stf.create_user(db, username=username, name=name, role=role, pin=pin,
                                                         branch_ids=branch_ids, by="test")


def open_staff_app(monkeypatch, db, *, username="admin", name="Test Admin", role="admin", branch_ids=None, code="",
                   login=True):
    from streamlit.testing.v1 import AppTest
    monkeypatch.setattr("app.db.get_db", lambda: db)
    monkeypatch.setattr(config, "STAFF_ACCESS_CODE", code)
    monkeypatch.setenv("STAFF_REFRESH_SECONDS", "0")
    at = AppTest.from_file(str(ROOT / "staff_app.py"), default_timeout=30)
    if login:
        make_user(db, username, name, role, branch_ids)
        at.session_state["staff_user"] = username
        at.session_state["last_active"] = time.time()
    return at.run()


def go(at, view: str):
    """Open one staff screen, as a click on that screen in the sidebar menu does."""
    at.session_state["view"] = view
    return at.run()


def screens(at) -> list:
    """The screens this person may open (the sidebar menu, without Home)."""
    return list(at.session_state["my_views"])


def title(at) -> str:
    """The screen's title in the page header, e.g. "🔔 New orders" (the menu group sits above it)."""
    html = next((m.value for m in at.markdown if 'class="ut-title"' in m.value), "")
    return html.split('class="ut-title">', 1)[-1].split("</div>", 1)[0] if html else ""


def header(at) -> str:
    """The chips at the top right: branch, taking orders or closed, day open."""
    return next((m.value for m in at.markdown if 'class="ut-chips"' in m.value), "")
