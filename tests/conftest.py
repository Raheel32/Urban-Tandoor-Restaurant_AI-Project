import os

# Must be set BEFORE the app is imported (settings are read at import time).
os.environ["EMBEDDING_PROVIDER"] = "fake"
os.environ["VECTOR_SEARCH_MODE"] = "python"
os.environ["AUTO_REINDEX"] = "true"
os.environ["EMBED_SLEEP_SECONDS"] = "0"          # no rate-limit pauses in tests
os.environ["STAFF_PIN_ROUNDS"] = "1000"          # real PIN hashing is slow on purpose (200,000 rounds); tests need not be

# The tests check the business rules with their DEFAULT settings. Your own .env (e.g. a 30-minute grace period or other
# stay times) must not change what the tests expect, so these are fixed here. load_dotenv() never overrides a variable that
# is already set, so these win over .env.
TEST_DEFAULTS = {
    # orders
    "ORDERS_ENABLED": "true", "ORDER_TYPES": "pickup,dine_in,delivery", "ORDER_AUTO_ACCEPT": "false", "ORDER_KNOWN_DIRECT": "false",
    "DELIVERY_FEE_PKR": "", "MIN_DELIVERY_ORDER_PKR": "",
    "DELIVERY_FREE_ABOVE_PKR": "2500", "DELIVERY_SAMPLE_ZONES": "true", "ORDER_LAST_CALL_MINUTES": "30",
    "LIVE_CHAT_ENABLED": "true", "LIVE_CHAT_WAIT_MINUTES": "5", "LIVE_CHAT_IDLE_MINUTES": "10",
    "COMPLAINT_DAYS": "7", "COMPLAINT_CREDIT_DAYS": "30", "COMPLAINT_MAX_CREDIT_PKR": "2000",
    "VOICE_ENABLED": "true", "VOICE_MAX_SECONDS": "60", "VOICE_MAX_KB": "1500", "VOICE_PER_HOUR": "20",
    "VOICE_URDU_AS": "roman", "GEMINI_VOICE_MODEL": "",
    "WHATSAPP_ENABLED": "false", "WHATSAPP_TOKEN": "", "WHATSAPP_PHONE_NUMBER_ID": "", "WHATSAPP_VERIFY_TOKEN": "",
    "WHATSAPP_APP_SECRET": "", "WHATSAPP_API_VERSION": "v23.0",
    "WHATSAPP_ORDER_UPDATES": "CONFIRMED,READY,OUT_FOR_DELIVERY,REJECTED,CANCELLED", "WHATSAPP_MAX_PER_HOUR": "60",
    "PRINT_PAPER_MM": "80", "STAFF_ACCESS_CODE": "", "STAFF_API_KEY": "",
    # tables and reservations
    "RESERVATIONS_ENABLED": "true", "RES_SLOT_MINUTES": "30", "RES_STAY_MINUTES": "60,90,120", "RES_STAY_CHOICES": "60,90,120",
    "RES_GAP_MINUTES": "15",
    "RES_GRACE_MINUTES": "15", "RES_MIN_LEAD_MINUTES": "30", "RES_MAX_DAYS_AHEAD": "30", "RES_MAX_PARTY": "12",
    "RES_NO_SHOW_LIMIT": "2", "RES_RESERVED_SOON_MINUTES": "60",
    # bills and Day Close
    "TAX_PERCENT": "", "TAX_LABEL": "Sales tax", "MANAGER_CODE": "", "TIP_PRESETS": "5,10,15", "MAX_DISCOUNT_PERCENT": "50",
    "CASH_TOLERANCE_PKR": "0", "DEFAULT_FLOAT_PKR": "5000",
    # staff logins
    "STAFF_MIN_PIN_LENGTH": "4", "STAFF_MAX_FAILED_LOGINS": "5", "STAFF_LOCK_MINUTES": "15", "STAFF_TOKEN_HOURS": "8",
    "STAFF_TABLET_IDLE_MINUTES": "720", "STAFF_ALERT_SOUND": "true", "STAFF_ALERT_REPEAT_SECONDS": "120",
    "STAFF_IDLE_MINUTES": "30", "STAFF_START_SCREEN": "first", "REQUIRE_OPEN_DAY": "false",
    # extra order details and abuse protection
    "PAYMENT_CHOICES": "cash,card,online", "PAYMENT_ONLINE_DETAILS": "", "ORDER_PICKUP_MIN_LEAD_MINUTES": "20",
    "ORDER_PICKUP_MAX_HOURS": "12", "CHAT_LIMIT_PER_HOUR": "30", "CHAT_LIMIT_PER_DAY": "100", "CHAT_IP_LIMIT_PER_HOUR": "120",
    "CHAT_IP_LIMIT_PER_DAY": "400", "CHAT_GLOBAL_LIMIT_PER_DAY": "0", "ORDER_MAX_OPEN_PER_PHONE": "2",
    "CHAT_MAX_ORDERS_PER_CHAT": "3", "RES_MAX_ACTIVE_PER_PHONE": "2", "ORDER_CALL_TO_CONFIRM": "true",
    "ORDER_CALL_ABOVE_PKR": "5000",
    # customer app API and accounts
    "CUSTOMER_PIN_MIN": "4", "CUSTOMER_PIN_MAX": "6", "CUSTOMER_MAX_FAILED_LOGINS": "5", "CUSTOMER_LOCK_MINUTES": "15",
    "CUSTOMER_REMEMBER_DAYS": "30", "CUSTOMER_SESSION_HOURS": "12", "CUSTOMER_MAX_ADDRESSES": "3",
    "CUSTOMER_LOGIN_TRIES_PER_IP_HOUR": "30", "CUSTOMER_SIGNUPS_PER_IP_DAY": "10", "MAX_USER_MESSAGES_PER_SESSION": "40",
    "CHAT_REVIEW_MINUTES": "15", "UPSELL_MIN_PKR": "200",
    "PAIRINGS_ENABLED": "true", "PAIRINGS_DAYS": "90", "PAIRINGS_MIN_ORDERS": "30", "PAIRINGS_MIN_TOGETHER": "3",
    "PAIRINGS_MIN_SHARE": "0.15", "PAIRINGS_REFRESH_HOURS": "24", "APP_CORS_ORIGINS": "http://localhost:5173,http://127.0.0.1:5173",
    "API_TRUST_PROXY": "false", "RESTAURANT_PHONE": "", "CHAT_PERSIST_SESSIONS": "true", "CHAT_SESSION_TTL_HOURS": "24",
}
os.environ.update(TEST_DEFAULTS)

from pathlib import Path

import mongomock
import pytest
from fastapi.testclient import TestClient

from app.db import get_db
from app.ingest import ingest, load_workbooks
from app.main import app

DATA = Path(__file__).resolve().parents[1] / "data" / "json"


@pytest.fixture(autouse=True)
def _isolate_environment():
    """The Streamlit page copies secrets into os.environ (that is the point). Undo that after every test so settings such as
    APP_ACCESS_CODE can never leak into the next test."""
    before = dict(os.environ)
    yield
    os.environ.clear()
    os.environ.update(before)


@pytest.fixture(scope="session")
def workbooks():
    return load_workbooks(DATA)


@pytest.fixture()
def db(workbooks):
    """A fresh in-memory MongoDB, loaded with the real JSON data, for every test."""
    database = mongomock.MongoClient().urban_test
    ingest(database, *workbooks)
    return database


@pytest.fixture()
def client(db):
    app.dependency_overrides[get_db] = lambda: db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()
