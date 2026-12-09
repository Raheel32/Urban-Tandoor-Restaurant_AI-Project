"""The startup data check: every way the deployed app can end up with 'nothing to show' gets a precise explanation."""
from pathlib import Path

import mongomock
import pytest
from pymongo.errors import OperationFailure, ServerSelectionTimeoutError
from streamlit.testing.v1 import AppTest

from chatbot import factory
from chatbot.agent import ChatAgent
from chatbot.catalog import Catalog
from chatbot.health import PUBLIC_MESSAGE, check_data, uri_host
from chatbot.sessions import SessionStore
from chatbot.tools import ToolBox
from tests.test_chatbot_agent import ScriptedLLM

APP = str(Path(__file__).resolve().parents[1] / "streamlit_app.py")
URI = "mongodb+srv://Urban_Tandoor:SuperSecret123@urbantandoor.7rkdabw.mongodb.net/?retryWrites=true"


def broken_catalog(db, exc):
    cat = Catalog(db)

    def boom():
        raise exc
    cat.items = boom
    return cat


def test_healthy_database_passes(db):
    assert check_data(Catalog(db), "urban_tandoor", URI).ok is True


def test_empty_database_explains_wrong_db_name_or_missing_ingest():
    result = check_data(Catalog(mongomock.MongoClient().urban_tandoor), "urban_tandoor", URI)
    assert not result.ok and result.public == PUBLIC_MESSAGE
    assert "0 menu items" in result.owner and "MONGODB_DB" in result.owner and "app.ingest" in result.owner
    assert "urban_tandoor" in result.owner and "urbantandoor.7rkdabw.mongodb.net" in result.owner


@pytest.mark.parametrize("exc, fragment", [
    (OperationFailure("not authorized on urban_tandoor to execute command { find: 'menu_items' }", 13), "`read` role on 'urban_tandoor'"),
    (OperationFailure("bad auth : authentication failed", 18), "bad auth"),
    (ServerSelectionTimeoutError("timed out"), "0.0.0.0/0"),
    (OperationFailure("something odd", 99), "refused the request"),
    (RuntimeError("kaboom"), "RuntimeError"),
])
def test_each_failure_gets_its_own_instruction(db, exc, fragment):
    result = check_data(broken_catalog(db, exc), "urban_tandoor", URI)
    assert not result.ok and fragment in result.owner
    assert result.public == PUBLIC_MESSAGE and "not authorized" not in result.public     # customers never see internals


def test_messages_never_contain_the_username_or_password(db):
    for exc in (OperationFailure("not authorized", 13), ServerSelectionTimeoutError("x"), RuntimeError("y")):
        owner = check_data(broken_catalog(db, exc), "urban_tandoor", URI).owner
        assert "SuperSecret123" not in owner and "Urban_Tandoor:" not in owner
    assert uri_host(URI) == "urbantandoor.7rkdabw.mongodb.net" and uri_host("nonsense") == "?"


# ------------------------------------------------------------------ the page
def run_page(monkeypatch, database, show_lookups):
    monkeypatch.setenv("SHOW_LOOKUPS", show_lookups)
    monkeypatch.setattr(factory, "build_agent", lambda: ChatAgent(ScriptedLLM([]), ToolBox(database)))
    monkeypatch.setattr(factory, "build_store", lambda: SessionStore(database))
    return AppTest.from_file(APP, default_timeout=30).run()


def test_empty_database_shows_the_owner_the_cause_and_stops(monkeypatch):
    at = run_page(monkeypatch, mongomock.MongoClient().urban_tandoor, "true")
    assert not at.exception and len(at.chat_input) == 0
    assert "MONGODB_DB" in at.error[0].value and "app.ingest" in at.error[0].value


def test_empty_database_shows_customers_only_a_polite_message(monkeypatch):
    at = run_page(monkeypatch, mongomock.MongoClient().urban_tandoor, "false")
    assert at.error[0].value == PUBLIC_MESSAGE and len(at.chat_input) == 0


def test_page_recovers_on_refresh_once_the_data_is_there(monkeypatch, db):
    empty = mongomock.MongoClient().urban_tandoor
    at = run_page(monkeypatch, empty, "true")
    assert at.error and len(at.chat_input) == 0
    monkeypatch.setattr(factory, "build_agent", lambda: ChatAgent(ScriptedLLM([]), ToolBox(db)))   # data loaded / permissions fixed
    at.run()
    assert not at.error and len(at.chat_input) == 1


def test_permission_problem_is_explained(monkeypatch, db):
    class DeniedToolBox(ToolBox):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            self.catalog = broken_catalog(db, OperationFailure("not authorized on urban_tandoor", 13))
    monkeypatch.setenv("SHOW_LOOKUPS", "true")
    monkeypatch.setattr(factory, "build_agent", lambda: ChatAgent(ScriptedLLM([]), DeniedToolBox(db)))
    monkeypatch.setattr(factory, "build_store", lambda: SessionStore(db))
    at = AppTest.from_file(APP, default_timeout=30).run()
    assert "not allowed to read" in at.error[0].value and "Database Access" in at.error[0].value
