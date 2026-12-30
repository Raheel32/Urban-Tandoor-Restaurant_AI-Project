"""Index management. Indexes make queries fast; all functions are idempotent (safe to re-run)."""
import logging

from pymongo import ASCENDING

from . import config

log = logging.getLogger(__name__)

# (collection, keys) - chosen for the filters the API exposes
REGULAR_INDEXES = [
    ("menu_items", [("category_id", ASCENDING)]),
    ("menu_items", [("catalog_status", ASCENDING)]),
    ("menu_items", [("branches.branch_id", ASCENDING)]),
    ("menu_items", [("aliases.customer_phrase", ASCENDING)]),
    ("ingredients", [("supplier_id", ASCENDING)]),
    ("branch_stock", [("branch_id", ASCENDING), ("stock_status", ASCENDING)]),
    ("branch_stock", [("ingredient_id", ASCENDING)]),
    ("stock_movements", [("branch_id", ASCENDING), ("movement_date", ASCENDING)]),
    ("documents", [("doc_type", ASCENDING)]),
]


def ensure_session_index(db) -> None:
    """Saved chats delete themselves: MongoDB removes a document once its `expires_at` time has passed."""
    db["chat_sessions"].create_index("expires_at", expireAfterSeconds=0)


def ensure_order_indexes(db) -> None:
    """Orders: fast staff boards (branch + status), daily lists, a chat's own orders, and one order per client_key."""
    db["orders"].create_index([("branch_id", ASCENDING), ("status", ASCENDING)])
    db["orders"].create_index([("business_date", ASCENDING)])
    db["orders"].create_index([("session_id", ASCENDING)])
    db["orders"].create_index([("customer.phone", ASCENDING), ("status", ASCENDING)])     # abuse checks per phone
    db["whatsapp_seen"].create_index("expires_at", expireAfterSeconds=0)           # WhatsApp message ids (docs/WHATSAPP.md)
    db["whatsapp_chats"].create_index("sid")
    db["chat_limits"].create_index("expires_at", expireAfterSeconds=0)              # message counters clean themselves up
    db["orders"].create_index("client_key", unique=True, sparse=True)      # the same confirmation can never make two orders


def ensure_reservation_indexes(db) -> None:
    """Tables, bookings and slot locks. (Slot locks need no extra unique index: their _id IS the table + time.)"""
    db["tables"].create_index([("branch_id", ASCENDING), ("table_no", ASCENDING)], unique=True)
    db["table_access"].create_index("code", unique=True)                          # app/table_access.py
    db["table_access"].create_index([("branch_id", ASCENDING), ("table_no", ASCENDING)])
    db["table_requests"].create_index([("branch_id", ASCENDING), ("at", ASCENDING)])
    db["orders"].create_index("table_visit", sparse=True)
    db["reservations"].create_index([("branch_id", ASCENDING), ("date", ASCENDING)])
    db["reservations"].create_index([("status", ASCENDING), ("start", ASCENDING)])
    db["reservations"].create_index([("guest.phone", ASCENDING)])
    db["reservations"].create_index("client_key", unique=True, sparse=True)
    db["table_slots"].create_index([("branch_id", ASCENDING), ("slot", ASCENDING)])
    db["table_slots"].create_index([("reservation_no", ASCENDING)])
    db["table_slots"].create_index([("hold", ASCENDING)])


def ensure_billing_indexes(db) -> None:
    """Bills by branch/status/day, and what Day Close adds up. (One open day per branch is enforced by day_locks' _id.)"""
    db["bills"].create_index([("branch_id", ASCENDING), ("status", ASCENDING)])
    db["bills"].create_index([("business_date", ASCENDING)])
    db["bills"].create_index([("payments.day_no", ASCENDING)])
    db["bills"].create_index([("refunds.day_no", ASCENDING)])
    db["orders"].create_index([("bill_no", ASCENDING)])
    db["day_sessions"].create_index([("branch_id", ASCENDING), ("status", ASCENDING)])
    db["cash_moves"].create_index([("day_no", ASCENDING)])


def ensure_staff_indexes(db) -> None:
    """Staff accounts, API login tokens (deleted by MongoDB when they expire) and the activity log. See docs/STAFF.md."""
    from .staff import ensure_roles
    db["staff_users"].create_index([("name_key", ASCENDING), ("active", ASCENDING)])
    db["staff_sessions"].create_index("expires_at", expireAfterSeconds=0)
    db["staff_sessions"].create_index([("username", ASCENDING)])
    db["activity_log"].create_index([("at", ASCENDING)])
    db["activity_log"].create_index([("branch_id", ASCENDING), ("at", ASCENDING)])
    db["activity_log"].create_index([("ref", ASCENDING)])
    db["assistant_usage"].create_index("expires_at", expireAfterSeconds=0)     # daily question counters clean themselves up
    ensure_roles(db)


def ensure_inventory_indexes(db) -> None:
    """Stock history per branch/ingredient, deliveries, purchase orders and counts. See docs/INVENTORY.md."""
    db["stock_movements"].create_index([("branch_id", ASCENDING), ("ingredient_id", ASCENDING), ("movement_date", ASCENDING)])
    db["stock_movements"].create_index([("movement_type", ASCENDING), ("movement_date", ASCENDING)])
    db["deliveries"].create_index([("branch_id", ASCENDING), ("business_date", ASCENDING)])
    db["purchase_orders"].create_index([("branch_id", ASCENDING), ("status", ASCENDING)])
    db["stock_counts"].create_index([("branch_id", ASCENDING), ("status", ASCENDING)])


def ensure_customer_indexes(db) -> None:
    """Customer app accounts: login tokens delete themselves when they expire; an account's orders are found fast."""
    db["customer_sessions"].create_index("expires_at", expireAfterSeconds=0)
    db["customer_sessions"].create_index([("phone", ASCENDING)])
    db["orders"].create_index([("customer_account", ASCENDING)], sparse=True)


def ensure_service_setup(db) -> None:
    """Everything live service needs: order, booking, billing, staff and inventory indexes, the roles, and the tables
    (created once from branch data)."""
    from .delivery import ensure_sample_zones, ensure_zone_indexes
    from .reservations import ensure_tables
    ensure_order_indexes(db)
    ensure_reservation_indexes(db)
    ensure_billing_indexes(db)
    ensure_staff_indexes(db)
    ensure_inventory_indexes(db)
    ensure_customer_indexes(db)
    ensure_tables(db)
    ensure_zone_indexes(db)
    db["complaints"].create_index([("order_no", 1), ("created_at", -1)])      # app/complaints.py
    db["complaints"].create_index([("branch_id", 1), ("status", 1)])
    db["customer_credits"].create_index([("phone", 1), ("status", 1)])
    db["rider_sessions"].create_index("expires_at", expireAfterSeconds=0)       # app/riders.py
    db["riders"].create_index("name_key", unique=True)
    db["orders"].create_index([("rider.phone", 1), ("status", 1)], sparse=True)
    db["orders"].create_index([("rider_cash.status", 1)], sparse=True)
    db["rider_handins"].create_index([("branch_id", 1), ("at", -1)])
    db["loyalty_log"].create_index([("phone", 1), ("at", -1)])                 # app/loyalty.py
    db["loyalty_log"].create_index([("at", -1)])
    db["loyalty_log"].create_index("order_no", sparse=True)
    db["loyalty"].create_index([("points", -1)])
    db["ratings"].create_index([("branch_id", 1), ("created_at", -1)])          # app/ratings.py
    db["ratings"].create_index([("created_at", -1)])
    db["expenses"].create_index([("branch_id", 1), ("month", 1)])               # app/expenses.py
    db["expenses"].create_index("client_key", unique=True, sparse=True)
    db["pay_entries"].create_index([("username", 1), ("month", 1)])             # app/payroll.py
    db["salary_slips"].create_index([("month", 1), ("status", 1)])
    db["promo_uses"].create_index([("code", 1)])                                # app/promos.py
    db["push_subs"].create_index([("order_no", 1)])                             # app/push.py
    db["push_subs"].create_index("expires_at", expireAfterSeconds=0)
    db["supplier_entries"].create_index([("branch_id", 1), ("supplier_id", 1)])  # app/suppliers.py
    db["supplier_entries"].create_index("client_key", unique=True, sparse=True)
    db["deliveries"].create_index([("branch_id", 1), ("supplier_id", 1)])
    db["schedule"].create_index([("branch_id", 1), ("date", 1)])                # app/schedule.py
    db["schedule"].create_index([("username", 1), ("date", 1)])
    db["gift_cards"].create_index("code_hash", unique=True)                     # app/giftcards.py
    db["gift_cards"].create_index("client_key", unique=True, sparse=True)
    db["attendance"].create_index([("branch_id", 1), ("date", 1)])            # app/attendance.py
    db["attendance"].create_index([("username", 1), ("open", 1), ("date", -1)])
    db["orders"].create_index([("branch_id", 1), ("partner.ref", 1)], sparse=True)
    db["orders"].create_index([("completed_at", 1)], sparse=True)
    db["marketing"].create_index([("ok", 1), ("at", -1)])                       # the Leads screen (docs/MARKETING.md)
    db["member_codes"].create_index("expires_at", expireAfterSeconds=0)         # app/rewards.py
    db["member_codes"].create_index([("phone", 1)])
    db["customers"].create_index("ref_code", unique=True, sparse=True)
    db["referrals"].create_index([("by", 1), ("status", 1)])
    db["past_members"].create_index("until", expireAfterSeconds=0)
    db["spins"].create_index([("at", -1)])
    db["orders"].create_index([("points_phone", 1)], sparse=True)
    db["hub"].create_index("code", unique=True)                                 # app/hub.py
    db["suggestions"].create_index([("status", 1), ("created_at", -1)])         # app/suggestions.py
    ensure_sample_zones(db)                 # the sample delivery areas, once (app/delivery.py)


def ensure_indexes(db) -> None:
    for coll, keys in REGULAR_INDEXES:
        db[coll].create_index(keys)
    ensure_session_index(db)
    ensure_service_setup(db)


def ensure_vector_index(db) -> str:
    """Create the Atlas Vector Search index on documents.embedding. Returns a short status message."""
    from pymongo.operations import SearchIndexModel
    coll = db["documents"]
    try:
        if any(i["name"] == config.VECTOR_INDEX_NAME for i in coll.list_search_indexes()):
            return "exists"
        coll.create_search_index(SearchIndexModel(
            name=config.VECTOR_INDEX_NAME, type="vectorSearch",
            definition={"fields": [
                {"type": "vector", "path": "embedding", "numDimensions": config.EMBEDDING_DIM, "similarity": "cosine"},
                {"type": "filter", "path": "doc_type"}]}))
        return "created (Atlas needs about a minute to build it)"
    except Exception as exc:
        return f"could not create automatically ({str(exc)[:100]}). Create it in the Atlas UI - see README"
