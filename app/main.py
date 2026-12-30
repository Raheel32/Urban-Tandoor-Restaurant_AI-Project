"""
FastAPI application.   Run:  uvicorn app.main:app --reload     then open http://127.0.0.1:8000/docs
"""
import logging
import threading
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, RedirectResponse
from pymongo.errors import PyMongoError

from . import config, whatsapp
from .db import close_client, get_db
from .indexes import ensure_indexes
from .routers.crud import all_crud_routers
from .routers.extras import router as extras_router
from .routers.orders import router as orders_router
from .routers.reservations import router as reservations_router, tables_router
from .routers.billing import bills_router, days_router
from .routers.auth import activity_router, auth_router, staff_router
from .routers.reports import router as reports_router
from .routers.inventory import counts_router, po_router, router as inventory_router
from .routers.assistant import router as assistant_router
from .routers.chat import account_router as customer_account_router, router as chat_router
from .routers.customers import router as customers_router
from .routers.whatsapp import router as whatsapp_router
from .routers.riders import router as riders_router
from .routers.site import router as site_router
from .routers.club import router as club_router
from .routers.dash import router as dash_router

log = logging.getLogger("api")

DESCRIPTION = """
CRUD API for the **Urban Tandoor** restaurant data stored in MongoDB.

* Every collection has the same endpoints: `POST`, `GET` (list), `GET /{id}`, `PUT /{id}`, `PATCH /{id}`, `DELETE /{id}`.
* `branch-stock` uses a composite id: `BRANCH_ID:INGREDIENT_ID`, e.g. `UTG-KHI-001:ING001`.
* `GET /search` finds dishes by meaning; `GET /availability/{branch_id}` gives live portions from stock.
* Changing menu items, deals, rules, allergens or ingredients automatically refreshes their embeddings in the background.
* `/orders` places and manages real orders (pickup, dine-in, delivery). Prices and stock are always checked by the server;
  set `STAFF_API_KEY` in `.env` to require an `X-Staff-Key` header. See docs/ORDERS.md.
* `/tables` and `/reservations` manage tables, bookings, walk-ins and no-shows. See docs/RESERVATIONS.md.
* `/bills` (discounts, tips, split payments, voids, receipts) and `/days` (Start Day, cash in/out, blind Close Day). See docs/BILLING.md.
* `/auth/login` gives staff a token (`Authorization: Bearer <token>`); every staff endpoint checks the role's permissions.
  `/staff` manages accounts and roles, `/activity` shows who did what, `/reports` gives sales, items, orders, bookings,
  discounts/voids, Day Close and staff numbers (JSON or CSV). Until the first staff account exists the API stays open.
  See docs/STAFF.md.
* `/inventory` (stock, wastage, corrections, deliveries), `/stock-counts` (blind stock-take) and `/purchase-orders`
  (suggested orders, approve, send, receive). See docs/INVENTORY.md.
* `/assistant/ask` answers managers' questions in plain English or Roman Urdu from the reports, stock and Day Close data
  their role may see, and can prepare DRAFT purchase orders. See docs/ASSISTANT.md.
* `/chat` and `/customer` are the public API of the customer app (React): chat, cart buttons, checkout, live order
  tracking, the menu with pictures, and customer accounts (phone + PIN). `/customers` lets staff reset a customer's PIN.
  See docs/APP_API.md.
* `/dash` is what the staff dashboard (React, `staff/`) uses: one address per screen and per button. See
  docs/STAFF_DASHBOARD.md.
"""


STARTUP_WAIT_SECONDS = 5          # wait at most this long for the database setup before opening the port


def _setup_database(get) -> None:
    started = time.monotonic()
    try:
        ensure_indexes(get())                 # cheap and idempotent
        log.warning("Database ready (indexes checked) in %.1f s", time.monotonic() - started)
    except Exception as exc:                  # keep the app up so /health can show what is wrong
        log.warning("Could not ensure indexes at startup: %s", exc)


def _every_minute(get, stop: threading.Event) -> None:
    """While the API runs: "How was your food?" on WhatsApp, 30 minutes after an order is completed (docs/RATINGS.md)."""
    while not stop.wait(60):
        try:
            whatsapp.ask_ratings(get())
        except Exception as exc:              # e.g. the database is away for a moment: try again next minute
            log.warning("Rating questions could not be sent: %s", exc)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """The database setup runs in the background. Hosts like Render give up when the port does not open quickly, and a
    slow database must not keep the API from starting (/health shows the database's state)."""
    get = app.dependency_overrides.get(get_db, get_db)          # honours test overrides
    setup = threading.Thread(target=_setup_database, args=(get,), name="db-setup", daemon=True)
    setup.start()
    setup.join(STARTUP_WAIT_SECONDS)          # usually done in a second or two; otherwise it carries on in the background
    if setup.is_alive():
        log.warning("Database setup is still running; the API starts now and the setup finishes in the background")
    stop = threading.Event()
    if whatsapp.enabled() and config.RATINGS_ENABLED:
        threading.Thread(target=_every_minute, args=(get, stop), name="rating-questions", daemon=True).start()
    yield
    stop.set()
    close_client()


app = FastAPI(title="Urban Tandoor API", version="1.0.0", description=DESCRIPTION, lifespan=lifespan)

for r in all_crud_routers():
    app.include_router(r)
app.include_router(extras_router)
app.include_router(orders_router)
app.include_router(tables_router)
app.include_router(reservations_router)
app.include_router(bills_router)
app.include_router(days_router)
app.include_router(auth_router)
app.include_router(staff_router)
app.include_router(activity_router)
app.include_router(reports_router)
app.include_router(inventory_router)
app.include_router(counts_router)
app.include_router(po_router)
app.include_router(assistant_router)
app.include_router(chat_router)
app.include_router(customer_account_router)
app.include_router(customers_router)
app.include_router(whatsapp_router)
app.include_router(riders_router)
app.include_router(site_router)
app.include_router(club_router)
app.include_router(dash_router)

# The customer app runs on another address (Vite: http://localhost:5173, later Vercel), so browsers need CORS permission.
# Only the addresses in APP_CORS_ORIGINS are allowed. No cookies are used: logins travel in the Authorization header.
app.add_middleware(CORSMiddleware, allow_origins=config.APP_CORS_ORIGINS, allow_credentials=False,
                   allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"], allow_headers=["Authorization", "Content-Type", "X-Voice-Seconds"])


@app.exception_handler(PyMongoError)
async def mongo_error_handler(_: Request, exc: PyMongoError):
    return JSONResponse(status_code=503, content={"detail": f"Database error: {str(exc)[:200]}"})


@app.get("/", include_in_schema=False)
def root():
    return RedirectResponse("/docs")
