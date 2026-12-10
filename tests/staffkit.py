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
