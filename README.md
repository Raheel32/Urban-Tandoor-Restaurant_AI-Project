# Urban Tandoor – AI restaurant system (MongoDB + Gemini + FastAPI + Streamlit)

[![Tests](https://github.com/Raheel32/Urban-Tandoor-Restaurant_AI-Project/actions/workflows/tests.yml/badge.svg)](https://github.com/Raheel32/Urban-Tandoor-Restaurant_AI-Project/actions/workflows/tests.yml)

![Urban Tandoor](assets/urban-tandoor-ai-dining-experience.png)

A customer **AI chat assistant** that answers menu questions, shows the menu as picture cards, takes orders (with a picture
of every dish on the summary and receipt) and books tables, a **staff app** for the
kitchen, floor, bills, Day Close and stock (with logins, roles and reports), an **AI manager assistant** that answers
questions about the restaurant's own numbers, and a **FastAPI** backend, all on **MongoDB Atlas**.

| Guide | What it covers |
|---|---|
| this README | setup, the data, the API, MongoDB concepts |
| [docs/CHATBOT.md](docs/CHATBOT.md) | the customer chat assistant |
| [docs/ORDERS.md](docs/ORDERS.md) | orders: pickup, dine-in, delivery, kitchen |
| [docs/RESERVATIONS.md](docs/RESERVATIONS.md) | tables, bookings, walk-ins, the floor |
| [docs/BILLING.md](docs/BILLING.md) | bills, discounts, tips, split payments, voids, Day Close |
| [docs/STAFF.md](docs/STAFF.md) | staff logins, roles, approvals, activity log, reports |
| [docs/INVENTORY.md](docs/INVENTORY.md) | stock, wastage, deliveries, purchase orders, stock counts, food cost |
| [docs/ASSISTANT.md](docs/ASSISTANT.md) | the AI manager assistant (Ask AI): questions about sales, cash, staff and stock |
| [docs/BACKUP.md](docs/BACKUP.md) | go-live safety: nightly encrypted database backups, restore, and tests run by GitHub |
| [docs/EVALS.md](docs/EVALS.md) | AI evaluation: scoring both assistants with the real Gemini model |
| [docs/PROTECTION.md](docs/PROTECTION.md) | abuse protection: message limits, order caps per phone, 📞 call-to-confirm |
| [web/README.md](web/README.md) | **the customer app (React)**: run it, put it on your phone, add the widget to a website |
| [staff/README.md](staff/README.md) | **the staff dashboard (React + TypeScript)**: run it, put it on Vercel, the kitchen tablet. How it works: [docs/STAFF_DASHBOARD.md](docs/STAFF_DASHBOARD.md) |
| [docs/APP_API.md](docs/APP_API.md) | the API behind the customer app: chat, cart buttons, checkout, tracking, customer accounts |
| [docs/WHATSAPP.md](docs/WHATSAPP.md) | the WhatsApp chatbot (Meta's official API): setup step by step, free test number, ngrok |
| [docs/IMAGES.md](docs/IMAGES.md) | dish pictures and the persona image |
| [docs/DEPLOY.md](docs/DEPLOY.md) | putting the apps online |
| [docs/RENDER.md](docs/RENDER.md) | the API + WhatsApp chatbot online on Render (free plan), step by step |
| [docs/PRINTING.md](docs/PRINTING.md) | kitchen tickets and bills, the Printing settings screen, kitchen stations |
| [docs/PRINTER_SETUP.md](docs/PRINTER_SETUP.md) | connecting a USB, Bluetooth or network printer, auto-print without the print window |

The data pipeline at the heart of it loads the two JSON files (menu catalog + two-branch inventory) into **MongoDB Atlas** as embedded
documents, creates **Gemini embeddings** for semantic search, and exposes **CRUD for every collection**
through **FastAPI**.

```
 data/json/*.json ─► TRANSFORM ─► VALIDATE ─► UPSERT ─► INDEXES ─► EMBED ─► MongoDB Atlas
                     embed lists   Pydantic +  only changed   (also vector   only changed       │
                     into documents references  documents     search index)  documents          ▼
                                                                                         FastAPI  (/docs)
                                                                      CRUD ◄── GET/POST/PUT/PATCH/DELETE
                                                                      GET /search · GET /availability/{branch}
```

---------------------------------------------------------------------------------------------------

## 1. Setup (about 15 minutes, no Docker needed)

### 1.1 Create the free Atlas database
1. Sign up at **mongodb.com/cloud/atlas** → **Create** a free **M0** cluster (any region near you).
2. **Database Access** → *Add New Database User* → username + password (write the password down).
3. **Network Access** → *Add IP Address* → **Add Current IP Address** (or `0.0.0.0/0` for a demo; not for real data).
4. **Clusters → Connect → Drivers** → copy the connection string:
   `mongodb+srv://USER:<password>@cluster0.xxxxx.mongodb.net/?retryWrites=true&w=majority`

### 1.2 Install and configure
```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements-dev.txt
if (-not (Test-Path .env)) { Copy-Item .env.example .env }   # makes .env once; never replaces yours
```
Edit `.env`:
* `MONGODB_URI` → your string with the real password. Special characters must be URL-encoded (`@` → `%40`, `#` → `%23`).
* `GEMINI_API_KEY` → free key from aistudio.google.com/apikey (or set `EMBEDDING_PROVIDER=fake` to test without it).

### 1.3 Load the data, then start the API
```powershell
python -m app.ingest --dry-run        # validate the JSON only, write nothing
python -m app.ingest                  # load everything + embeddings + Atlas vector index
uvicorn app.main:app --reload         # API on http://127.0.0.1:8000
```
Open **http://127.0.0.1:8000/docs**. Every endpoint can be tried from the browser (button *Try it out*).

---------------------------------------------------------------------------------------------------

## 2. What is stored (10 collections + 2 system collections)

| Collection | Documents | Notes |
|---|---:|---|
| `menu_items` | 118 | **Embedded:** `variants[]`, `addons[]`, `aliases[]`, `branches[]` (price/availability per branch), `recipe[]` |
| `categories` | 8 | |
| `deals` | 6 | **Embedded:** `items[]` |
| `ingredients` | 60 | references `supplier_id` |
| `suppliers` | 7 | |
| `branches` | 2 | |
| `branch_stock` | 120 | `_id` = `BRANCH_ID:INGREDIENT_ID` |
| `stock_movements` | 8 | |
| `allergen_guide`, `service_rules` | 8, 7 | |
| `orders` | – | real orders from the chat, the staff app or the API (see **docs/ORDERS.md**) |
| `counters` | – | the next order / booking number per year (`ORD-2026-000001`, `RES-2026-000001`) |
| `tables` | 42 | created once from the branch data (PECHS 18, Gulshan 24); staff can edit them (see **docs/RESERVATIONS.md**) |
| `reservations` | – | table bookings and walk-ins |
| `table_slots` | – | 15-minute locks that make double booking impossible |
| `bills` | – | bills with discounts, payments, tips, refunds (see **docs/BILLING.md**) |
| `day_sessions`, `day_locks`, `cash_moves` | – | Start Day / Close Day per branch, the one-open-day lock, cash in and out |
| `documents` | 199 | text + 768-number embedding for semantic search |
| `ingest_runs` | – | one row per ingest: when, result, stats |

Not loaded: `START_HERE`, `Dashboard`, `Menu_Availability` (documentation / derived values). Live availability is computed from stock instead.

One menu document (shortened, values illustrative):
```json
{ "_id": "MENU001", "menu_id": "MENU001", "item_name": "Chicken Biryani", "base_price_pkr": 420.0,
  "variants": [ {"variant_id": "...", "variant_name": "...", "price_pkr": 420.0} ],
  "addons":   [ {"addon_id": "...", "addon_name": "...", "price_pkr": 100.0, "selectable": "Yes"} ],
  "aliases":  [ {"alias_id": "...", "customer_phrase": "chicken biryani", "language": "English"} ],
  "branches": [ {"branch_id": "UTG-KHI-001", "enabled_for_order": "Yes", "price_pkr": 420.0} ],
  "recipe":   [ {"ingredient_id": "ING001", "ingredient_name": "...", "qty_per_portion": 0.2} ] }
```

---------------------------------------------------------------------------------------------------

## 3. Using the API

| Method & path | Purpose |
|---|---|
| `POST /menu-items` | create (409 if the id exists, 422 if the data is invalid) |
| `GET /menu-items?skip=0&limit=50&q=biryani&branch_id=UTG-KHI-001` | list, paginate, filter, search |
| `GET /menu-items/{id}` | read one (404 if missing) |
| `PUT /menu-items/{id}` | replace the whole document |
| `PATCH /menu-items/{id}` | change only the fields you send; `null` removes a field; lists are replaced whole |
| `DELETE /menu-items/{id}` | delete (409 if something still references it) |
| `GET /search?q=spicy chicken rice&k=5&doc_type=menu_item` | search by meaning |
| `GET /availability/{branch_id}` | live portions per dish from current stock |
| `POST /admin/reindex` | re-embed changed documents now (`?force=true` re-embeds all) |
| `GET /health` | API + database check |

The same six endpoints exist for: `/menu-items`, `/categories`, `/deals`, `/ingredients`, `/suppliers`,
`/branches`, `/branch-stock`, `/stock-movements`, `/allergens`, `/service-rules`.

PowerShell examples:
```powershell
Invoke-RestMethod http://127.0.0.1:8000/menu-items/MENU001

Invoke-RestMethod -Method Patch -Uri http://127.0.0.1:8000/menu-items/MENU001 `
  -ContentType "application/json" -Body '{"base_price_pkr": 450}'

Invoke-RestMethod -Method Patch -Uri "http://127.0.0.1:8000/branch-stock/UTG-KHI-001:ING001" `
  -ContentType "application/json" -Body '{"available": 12.5, "stock_status": "REORDER"}'

Invoke-RestMethod "http://127.0.0.1:8000/search?q=something spicy with rice&k=3"
```

**Embeddings stay fresh automatically.** After a create/update/delete on menu items, deals, ingredients, allergens or
rules, the changed documents are re-embedded in the background (only those whose text changed).
Turn that off with `AUTO_REINDEX=false` in `.env` and use `POST /admin/reindex` instead.

---------------------------------------------------------------------------------------------------

## 4. Updating data later

Replace the JSON files in `data/json/` (names can change; files are recognised by their sheet names) and run
`python -m app.ingest` again. It is **idempotent**: unchanged documents are skipped, so the second run says
`inserted=0 updated=0` everywhere and embeds nothing.

| Option | Meaning |
|---|---|
| `--dry-run` | validate only |
| `--prune` | also delete documents that are no longer in the files (**also deletes documents you created through the API**; never stock) |
| `--force` | re-embed everything |
| `--embed-only` | skip loading; only rebuild embeddings / vector index |
| `--json-dir PATH` | read the files from another folder |
| `--reset-stock` | throw away live stock levels and movements and load the JSON numbers again (asks you to type RESET) |

**Stock is seed-only** (docs/INVENTORY.md section 1.7): once the app receives deliveries and counts stock, re-loading
never changes stock levels or movement history. It only adds rows for new ingredients.

Caution: the JSON files are the source of truth *for ingestion*. If you edited a document through the API and then
ingest again, the file's version wins for documents that exist in the file.

---------------------------------------------------------------------------------------------------

## 5. MongoDB concepts, mapped to this project

* **Document database.** A document is JSON-like (stored as BSON) and can hold lists and sub-documents. A collection is a
  set of documents, similar to a table but without a fixed schema.
* **`_id`.** Every document has a unique `_id`, always indexed. We use the business key (`MENU001`, or `BRANCH:ING` for stock) so
  loading the same data twice updates the same document instead of creating a duplicate (idempotency).
* **Embed vs reference** (the main design decision in MongoDB):
  * *Embed* data that is read together and belongs to one parent: a dish and its sizes, add-ons, aliases, branch prices and
    recipe. One read returns everything, no joins.
  * *Reference* (store an id) data with its own life or shared by many: ingredients, suppliers, branches, and stock levels that change daily.
  * Trade-off: embedded copies can go stale (the recipe stores `ingredient_name`; an ingest refreshes it) and an embedded add-on price
    appears in every dish that offers it. We accepted this because the catalog changes rarely and is read constantly.
* **No foreign keys.** MongoDB will happily store an orphan. So `app/transform.py` checks every reference before writing, and the
  API refuses to delete a branch/ingredient/supplier/category that is still in use (409).
* **Schema discipline.** MongoDB is schema-less; `app/schemas.py` (Pydantic) is the schema. The same models validate the JSON at
  ingest time and every API request, so wrong types, negative prices and misspelled fields are rejected.
* **Indexes** (`app/indexes.py`) make the filters fast: category, branch, alias phrase, branch+stock status, and so on.
* **Why PyMongo (sync) instead of async Motor?** Plain `def` endpoints are easier to read and debug for a first API; FastAPI runs
  them in a thread pool, so requests do not block each other. Motor is deprecated in favour of PyMongo's own async client, which is
  an easy upgrade later.
* **Dates** are ISO strings (`2026-10-31`): sortable, JSON friendly, no time-zone surprises for date-only data.

### Embeddings and vector search
* An embedding turns text into a vector of 768 numbers; texts with similar meaning have vectors that point the same way
  (cosine similarity). Documents are embedded with task type `RETRIEVAL_DOCUMENT`, questions with `RETRIEVAL_QUERY`.
* Only **stable text** is embedded (names, descriptions, prices, aliases, rules). **Live stock is not**: it changes hourly, so
  `/availability` computes it from `branch_stock` at question time. Meaning from embeddings, facts from the database
  = *hybrid retrieval*, the standard design for RAG chatbots.
* Search engines: **Atlas `$vectorSearch`** (approximate nearest neighbour over an HNSW index, scales to millions) and an
  **in-Python exact search** used automatically while the Atlas index is building or if it is unavailable. For ~200 documents both
  answer in milliseconds. `GET /search` shows which engine answered (`"engine"`).
* The vector index is created by `python -m app.ingest`. Atlas needs about a minute to build it. If automatic creation is refused,
  create it in the Atlas UI: *Atlas Search → Create Search Index → JSON editor → collection `documents` → index name
  `documents_vector_index`, type **Vector Search*** and paste:
  ```json
  { "fields": [
      { "type": "vector", "path": "embedding", "numDimensions": 768, "similarity": "cosine" },
      { "type": "filter", "path": "doc_type" } ] }
  ```

---------------------------------------------------------------------------------------------------

## 5b. Chatbot, orders and the staff app
A customer chat assistant (Streamlit + Gemini, with a cart that becomes a real order) is built on top of this data. See **docs/CHATBOT.md**:
`streamlit run streamlit_app.py`. Chats have session IDs and are saved for 24 hours (docs/CHATBOT.md section 5b). To put it online (Streamlit Community Cloud), see **docs/DEPLOY.md**.

**Orders (pickup, dine-in, delivery)** and the **staff app** (`streamlit run staff_app.py --server.port 8502`: accept, kitchen,
pickup & delivery) are explained step by step in **docs/ORDERS.md**. The `/orders` API uses the same rules.

**Table bookings, walk-ins and the Floor / Reservations screens** are explained in **docs/RESERVATIONS.md** (`/tables`, `/reservations`).

**Bills, discounts, tips, split payments, voids, receipts and Day Close** are explained in **docs/BILLING.md** (`/bills`, `/days`).

**Staff logins (username + PIN), roles and permissions, manager approvals, the activity log and reports** are explained in
**docs/STAFF.md** (`/auth`, `/staff`, `/activity`, `/reports`). The first time you open the staff app it asks you to create the admin.

**The AI manager assistant** (the staff app's **Ask AI** screen and `/assistant/ask`) answers managers' questions such as
*How did PECHS do this week vs last week?* or *What should I reorder before Friday?* from the reports, Day Close and stock
data their role may see, shows where every number came from, and can prepare DRAFT purchase orders. See **docs/ASSISTANT.md**.

**Backups and automatic tests:** GitHub makes an encrypted backup of the database every night (kept 14 days) and runs all
the tests on every pull request. Back up, check and restore from your PC with `python -m app.backup`. See **docs/BACKUP.md**.

**AI evaluation:** `python -m evals.run` plays 51 scripted conversations against the real Gemini model (a throwaway copy of
the menu, never your data) and scores what both assistants do: the right dish and quantity, waiting for "yes" before
ordering, ignoring tricks, no made-up numbers. See **docs/EVALS.md**.

**Abuse protection:** the public chat limits messages per chat and per internet address, caps chat orders and bookings per
phone number, and marks first-time or unusual orders 📞 *call to confirm* so staff phone the customer before cooking.
See **docs/PROTECTION.md**.

**Customer app API:** `/chat` and `/customer` serve the new customer app (React): chat, – / + cart buttons, a
Checkout screen that needs no AI call, live order tracking, the picture menu, quick replies and an upsell, and customer
accounts (phone + their own PIN, saved addresses, "Dobara"). Staff reset a forgotten PIN on the **Customers** screen.
See **docs/APP_API.md**.

**Live staff screens:** 🔔 a ding-dong for every new order on whatever staff screen is open, ringing again while an order
waits for Accept, and a soft tone for new customer bookings. The **Kitchen display** is made for a tablet on the kitchen
wall (`?screen=kitchen`): big tiles, colours by cooking time and one big **Ready** button. See **docs/STAFF.md**, 6a.

## 6. Project layout
```
app/
  config.py        settings from .env
  db.py            MongoDB connection + FastAPI dependency
  schemas.py       Pydantic models + collection registry          <- add new fields here
  transform.py     JSON sheets -> embedded documents, reference checks
  ingest.py        python -m app.ingest   (idempotent upserts)
  documents.py     stored documents -> text for embedding
  embeddings.py    Gemini / fake embedder, incremental sync, background re-index
  search.py        Atlas $vectorSearch + Python fallback
  indexes.py       regular indexes + Atlas vector index
  routers/crud.py  one factory = CRUD for all 10 collections     <- add a CrudConfig to add a collection
  routers/extras.py  /search  /availability  /admin/reindex  /health
  orders.py        ALL order rules: checking, pricing, stock reservation, numbers, statuses   -> see docs/ORDERS.md
  routers/orders.py  /orders  (place, list, get, change status)
  reservations.py  ALL booking rules: tables, availability, slot locks, no-shows, floor   -> see docs/RESERVATIONS.md
  routers/reservations.py  /tables  /reservations
  numbering.py     ORD-/RES-/BILL-/DAY- numbers that never repeat
  bills.py         ALL bill rules: discounts, payments, tips, split, void, receipt   -> see docs/BILLING.md
  days.py          Start Day, cash in/out, blind Close Day
  money.py         Decimal money, exact splits, approvals
  routers/billing.py  /bills  /days
  staff.py         staff accounts, PIN hashing, lockout, roles/permissions, approvals, API tokens   -> see docs/STAFF.md
  activity.py      the activity log (who did what, when)
  reports.py       sales, best/slow sellers, busiest hours, orders, bookings, discounts/voids, Day Close, staff, stock (+ CSV)
  routers/auth.py  login dependencies; /auth  /staff  /activity
  routers/reports.py  /reports
  inventory.py     ALL stock rules: wastage, corrections, deliveries, purchase orders, blind counts   -> see docs/INVENTORY.md
  routers/inventory.py  /inventory  /stock-counts  /purchase-orders
  assistant.py     the AI manager assistant: permission-checked look-up tools, number check, daily limit -> see docs/ASSISTANT.md
  expenses.py      rent, electricity, repairs                                  -> see docs/EXPENSES.md
  payroll.py       salaries, advances, slips (admins only)                      -> see docs/SALARIES.md
  profit.py        what is left of a month                                     -> see docs/PROFIT.md
  promos.py        promo codes                                                 -> see docs/PROMO_CODES.md
  push.py          messages on the customer's phone                            -> see docs/NOTIFICATIONS.md
  suppliers.py     what is still owed to suppliers                             -> see docs/SUPPLIERS.md
  schedule.py      weekly staff schedule                                       -> see docs/SCHEDULE.md
  giftcards.py     gift cards                                                  -> see docs/GIFT_CARDS.md
  ownerreport.py   monthly report, also by email                               -> see docs/MONTHLY_REPORT.md
  taxinvoice.py    tax invoices: practice and test only, never live            -> see docs/TAX_INVOICES.md
  abuse.py         message limits, order/booking caps per phone, call-to-confirm  -> see docs/PROTECTION.md
  backup.py        encrypted database backups: create, verify, test-restore, restore  -> see docs/BACKUP.md
  routers/assistant.py  /assistant  /assistant/ask
  customers.py     customer app accounts: phone + PIN, lockout, saved addresses, forget me   -> see docs/APP_API.md
  hub.py, suggestions.py   the QR stand's page, guest Wi-Fi, suggestion box   -> see docs/HUB.md
  rewards.py       stamp card code, refer a friend, the wheel   -> see docs/STAMP_CARD.md
  routers/chat.py  /chat  /customer  (the customer app's API)      routers/customers.py  /customers (staff)
  main.py          FastAPI app
  common.py        tiny shared helpers (timestamps, text cleaning, branch lookup)
data/json/         the two JSON files
web/               the customer app (React + Vite): phone app, website widget        -> see web/README.md
chatbot/           the chat assistant (agent, tools, cart, Gemini adapter)  -> see docs/CHATBOT.md
                   webchat.py (the app's chat, one request at a time), suggest.py (quick replies, upsell)
docs/              the step-by-step guides
assets/            pictures used by the README and guides
check_mongo.py     python check_mongo.py : test your Atlas login (hidden password) and get a correctly encoded URI
streamlit_app.py   the customer chat page
staff_app.py       the staff app (login): orders, kitchen, handover, floor, reservations, bills, day close, today,
                   stock, purchasing, stock count, reports, Ask AI, customers, activity, staff
.github/workflows/ tests.yml (pytest on every pull request), backup.yml (nightly backup), evals.yml (AI evaluation)
evals/             the AI evaluation: cases/*.yaml, checks.py, scenario.py, run.py  -> see docs/EVALS.md
tests/             pytest -q  (519 tests, in-memory MongoDB, no internet needed)
```
**Adding a collection later:** add a model + `Coll(...)` in `schemas.py`, build its documents in `transform.py`, and add one
`CrudConfig` in `routers/crud.py`.

## 7. Tests
```powershell
pytest -q
```
They run against an in-memory MongoDB (mongomock) and the offline embedder, using your real JSON. They check ingestion,
idempotency, bad-data rejection, every CRUD path, filters, the delete guard, live availability against the original
snapshot values, search, background re-embedding, and orders (rules, stock reservation, numbering, statuses, the chat
confirmation step, the customer page and the staff app), and table bookings (slot locks, joined tables, no-shows,
walk-ins, the floor), billing (discounts, payments, splits, voids, Day Close) and staff logins (PINs, lockout, roles,
approvals, the activity log, reports and the API permissions) and inventory (wastage, deliveries, average cost,
purchase orders, blind stock counts, seed-only re-loads, the inventory reports and screens) and the AI manager assistant
(permissions and branches, every look-up tool, drafts, the number check, the daily limit, the API and the Ask AI screen;
a scripted stand-in plays the AI, so no internet is needed).

They never read the business settings in your `.env` (grace period, stay times, tax, ...): `tests/conftest.py` fixes them
at their defaults, so the tests give the same result on every PC.

## 8. Troubleshooting
| Symptom | Cause / fix |
|---|---|
| `ServerSelectionTimeoutError` / `/health` fails | Your IP is not allowed in Atlas *Network Access*, or the URI is wrong |
| `bad auth` / `Authentication failed` | Wrong user or password; URL-encode special characters in the password (`python check_mongo.py` does it for you) |
| `The DNS query name does not exist` / SRV error | Copy the `mongodb+srv://` string again; check VPN/DNS; make sure `dnspython` is installed |
| `GEMINI_API_KEY is not set` | Fill `.env`, or use `EMBEDDING_PROVIDER=fake` while testing |
| `/search` says `"engine": "python"` | Normal while the Atlas index builds (about a minute) or if it could not be created automatically |
| `N data problem(s) found; nothing was written` | Read the listed lines: they name the collection, id and field |
| Gemini 429 errors | Free-tier rate limit; the pipeline waits and retries, and progress is saved per batch, so just run it again |

## 9. Honest notes
* Built and tested end to end with an in-memory MongoDB and the offline embedder, plus a live HTTP smoke test. **Not executed against real
  Atlas or the Gemini API** (no outbound access where it was built). The code follows the official PyMongo and google-genai APIs; do the first
  real run with `python -m app.ingest` and read the log. Atlas vector-index creation is the part most likely to need the UI fallback above.
* Allergen fields in your data are marked unverified; do not let a chatbot claim a dish is allergen-free.
* Never commit `.env` (it is in `.gitignore`). If a password or key ever lands on GitHub, rotate it immediately.


## Persona and dish pictures
The chat assistant speaks as a formal, concise concierge and shows a picture of each dish it mentions. Pictures are stored in MongoDB
(`menu_images`). Create them with `python -m app.images ...` - full guide, costs and options in **docs/IMAGES.md**.
