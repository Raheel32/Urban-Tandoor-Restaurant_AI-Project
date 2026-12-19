"""The Render Blueprint (render.yaml, docs/RENDER.md) stays correct: right start command, health check, no secrets."""
from pathlib import Path

import yaml

from app import config

ROOT = Path(__file__).resolve().parents[1]
SECRETS = {"MONGODB_URI", "GEMINI_API_KEY", "WHATSAPP_TOKEN", "WHATSAPP_PHONE_NUMBER_ID", "WHATSAPP_VERIFY_TOKEN",
           "WHATSAPP_APP_SECRET", "STAFF_API_KEY"}


def service():
    return yaml.safe_load((ROOT / "render.yaml").read_text())["services"][0]


def test_the_api_service():
    s = service()
    assert s["type"] == "web" and s["runtime"] == "python" and s["plan"] == "free"
    assert s["startCommand"] == "uvicorn app.main:app --host 0.0.0.0 --port $PORT"
    assert s["buildCommand"] == "pip install -r requirements-api.txt" and (ROOT / "requirements-api.txt").exists()
    assert s["healthCheckPath"] == "/health"


def test_secrets_are_never_in_the_file():
    for var in service()["envVars"]:
        if var["key"] in SECRETS:
            assert "value" not in var, var["key"]
            assert var.get("sync") is False or var.get("generateValue") is True, var["key"]


def test_every_setting_exists_in_config():
    for var in service()["envVars"]:
        assert var["key"] == "PYTHON_VERSION" or hasattr(config, var["key"]), var["key"]


def test_api_requirements_have_the_server():
    text = (ROOT / "requirements-api.txt").read_text()
    assert "-r requirements.txt" in text and "fastapi" in text and "uvicorn" in text


def test_a_slow_database_does_not_stop_the_api_from_starting(monkeypatch):
    """Render gives up when the port does not open in time: the database setup must not block startup."""
    import threading
    import time

    from fastapi.testclient import TestClient

    import app.main as main
    started, release = threading.Event(), threading.Event()

    def slow(db):
        started.set()
        release.wait(10)                                  # a database that answers very slowly
    monkeypatch.setattr(main, "ensure_indexes", slow)
    monkeypatch.setattr(main, "STARTUP_WAIT_SECONDS", 0.2)
    t0 = time.monotonic()
    with TestClient(main.app) as client:
        assert started.is_set() and time.monotonic() - t0 < 3                 # the API is up while the setup still runs
        assert client.get("/docs").status_code == 200
    release.set()
