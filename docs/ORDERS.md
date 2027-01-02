# Real orders: pickup, dine-in and delivery (Phase 1)

Until now the chatbot built a cart **preview** and nothing reached the restaurant. Now a customer can place a **real order**
from the chat, staff accept it, the kitchen cooks it, and stock is reserved and used up along the way.

```
 CUSTOMER (streamlit_app.py)                     STAFF (staff_app.py)                         API (/orders)
 "2 biryani, delivery please"                    New orders ─ Accept / Reject                 same rules, for other
   └─ cart ─► review_order ─► "Shall I place it?"  Kitchen ─ Ready / Undo / Cancel               systems and for testing
              (nothing sent)        │ "yes"        Pickup & delivery ─ Handed over /
                                    ▼                Out for delivery / Delivered
                              place_order ─────► orders collection ◄──────────── app/orders.py (ALL the rules)
                                                      │
                                                      └─► branch_stock: reserve → release or consume
```

---------------------------------------------------------------------------------------------------

## 1. Set it up (10 minutes)

No new packages are needed. In PowerShell, in the project folder:

```powershell
.venv\Scripts\activate
git pull                                   # or copy the new files in
pip install -r requirements-dev.txt        # nothing new, but harmless
pytest -q                                  # 238 tests should pass
```

Add these lines to your `.env` (they are also in `.env.example`):

```ini
# ---- Orders ----
ORDERS_ENABLED=true                 # the chatbot may place orders
ORDER_TYPES=pickup,dine_in,delivery
ORDER_AUTO_ACCEPT=false             # false = staff must click Accept first (recommended while the data is demo data)
DELIVERY_FEE_PKR=                   # empty = "the restaurant will confirm the delivery charge"; or e.g. 150
MIN_DELIVERY_ORDER_PKR=             # empty = no minimum; or e.g. 1000
STAFF_ACCESS_CODE=                  # code for the staff app (empty = no code: only on your own PC)
STAFF_API_KEY=                      # X-Staff-Key for /orders (empty = open: only on your own PC)
```

The order indexes are created automatically when the API, the chat or the staff app starts. You can also create them now with
the ingest job (fine today, before any real orders exist; see section 9 for why not later):

```powershell
python -m app.ingest --skip-embeddings
```

---------------------------------------------------------------------------------------------------

## 2. Run the three parts

Open three PowerShell windows (activate `.venv` in each):

| Window | Command | Open |
|---|---|---|
| Customer chat | `streamlit run streamlit_app.py` | http://localhost:8501 |
| Staff app | `streamlit run staff_app.py --server.port 8502` | http://localhost:8502 |
| API (optional) | `uvicorn app.main:app --reload` | http://127.0.0.1:8000/docs |

---------------------------------------------------------------------------------------------------

## 3. Try the whole flow

**In the chat (8501):**
1. *"I want 2 chicken biryani for pickup from PECHS"* → the bot adds them and asks for your name and mobile number.
2. *"Ali Khan, 0300 1234567"* → the bot shows the summary (items, total, payment, phone as `+92 3** *** 4567`) and asks
   *"Shall I place this order?"*. **Nothing has been sent yet.**
3. *"Yes"* → you get an order number such as `ORD-2026-000001`. The sidebar now shows **📦 Your orders** with the live status.

**In the staff app (8502):**

4. **New orders** → the order is there with the note and the phone number → **Accept**.
5. **Kitchen** → it is under *Cooking*; "Still to make" adds up all dishes being cooked → **Ready**.
6. **Pickup & delivery** → **Handed over**. (A delivery order shows **Out for delivery**, then **Delivered**.)
7. Back in the chat, click **Refresh status** or ask *"Where is my order?"*.

Also try: *"cancel my order"* before staff accept it (allowed), and after (the bot asks you to call the restaurant).
Try delivery without an address, or dine-in with table 50 at PECHS (it has 18 tables): the bot asks again.

**With the API (PowerShell):**
```powershell
$body = '{"branch":"PECHS","order_type":"pickup","customer_name":"Ali Khan","phone":"03001234567",
          "items":[{"menu_id":"MENU001","quantity":2}]}'
Invoke-RestMethod -Method Post http://127.0.0.1:8000/orders -ContentType "application/json" -Body $body

Invoke-RestMethod "http://127.0.0.1:8000/orders?status=PENDING"

Invoke-RestMethod -Method Post http://127.0.0.1:8000/orders/ORD-2026-000001/status -ContentType "application/json" `
  -Body '{"status":"CONFIRMED","by":"Sana"}'
```
(If you set `STAFF_API_KEY`, add `-Headers @{"X-Staff-Key"="your key"}`.)

---------------------------------------------------------------------------------------------------

## 4. The life of an order

| Status | Meaning | Who moves it on | What happens to stock |
|---|---|---|---|
| `PENDING` | placed, waiting for the restaurant | staff: **Accept** or **Reject** (reason needed); customer may cancel | ingredients **reserved** (taken out of `available`) |
| `CONFIRMED` | accepted, being cooked | kitchen: **Ready**; staff may **Cancel** (reason needed) | still reserved |
| `READY` | ready for pickup / to serve / for the rider | **Handed over**, **Served**, or **Out for delivery**; kitchen **Undo** goes back to cooking | still reserved |
| `OUT_FOR_DELIVERY` | rider has it (delivery only) | **Delivered** | still reserved |
| `COMPLETED` | done (final) | – | **consumed**: `reserved` and `on_hand` go down, `consumed` goes up, a row is written to `stock_movements` |
| `REJECTED` / `CANCELLED` | will not be made (final) | – | **released**: back into `available` |

Every change is added to the order's `status_history` with the time, who did it and the reason.

---------------------------------------------------------------------------------------------------

## 5. Rules the code enforces (not just the prompt)

* **The customer must confirm.** `review_order` only checks and shows the summary. `place_order` is refused unless the customer has sent a
  **new message after the review** and the cart has **not changed** since. So the model cannot review and place in one go, even if it tries.
* **Prices and stock are checked again at placement**, through the same cart rules as before (orderable dish, approved size, add-ons,
  stock for the whole order). Nothing the caller sends is trusted except ids and quantities; the API has no price field at all.
* **No double orders.** Confirming twice (double click, network retry) returns the same order: each review has a key, and the database
  has a unique index on it. The API offers the same with the `Idempotency-Key` header.
* **No double-selling the last portion.** Stock is reserved with a conditional update, *"take 0.5 kg only if at least 0.5 kg is available"*,
  one ingredient at a time; if any one fails, the ones already taken are given back.
* **No double-clicks between staff.** A status change only succeeds if the order is still in the status the staff member saw.
* **Order numbers never repeat.** They come from an atomic counter (`counters` collection). If the counter is ever reset while old orders
  exist, the clash is detected and the counter jumps past the highest number in use.
* **Customer details by order type:** name always; Pakistani mobile number for pickup and delivery; full address for delivery; a table
  that exists and is in use at that branch for dine-in (Phase 2: a dine-in order is linked to the guests seated at that table). Phone numbers are stored as `+923XXXXXXXXX` and shown masked to the customer.
* **A customer can only see and cancel orders from their own chat**, and cancel only while the order is `PENDING`.

### 5a. The extra details the chat collects
After the name, phone and address, the AI asks one short question for each extra, skipping anything the customer already said:

| Order type | Extra | Stored as | Shown to staff |
|---|---|---|---|
| Delivery | **nearest landmark** (optional, "no landmark" is fine) | `delivery.landmark` | 📍 *Landmark: …* under the address |
| Delivery | **instructions for the rider** (optional), e.g. "call at the gate" | `delivery.instructions` | 🛵 blue box *For the rider: …* |
| Pickup | **when**: as soon as possible, or a time later today (`19:30`, `7:30 pm`) | `pickup_at` | ⏰ *ready by 19:30* |
| Pickup and delivery | **how they pay**: cash, card, or online transfer (`PAYMENT_CHOICES`) | `payment.choice` | the payment line; the Bills screen starts on that method |

Landmark and rider instructions are asked in **one** question, so ordering does not feel like a form. A kitchen note
("less spicy") still goes into the separate `note`.

The rules, in the code: a later pickup must be at least `ORDER_PICKUP_MIN_LEAD_MINUTES` (20) away and at most
`ORDER_PICKUP_MAX_HOURS` (12) ahead; a time that has already passed today means tomorrow (so "1 am" late at night works);
a way of paying that is not in `PAYMENT_CHOICES` is refused ("JazzCash", "Easypaisa" and "bank" all mean online transfer).

**Online transfer.** After the order is placed, the customer gets the account details from `PAYMENT_ONLINE_DETAILS`
(for example `JazzCash 0300 1234567 (Urban Tandoor)`) with the order number as the reference, or, if that setting is empty,
*"The restaurant will call you with the account details."*. The kitchen can cook straight away, but the order card shows
💳 **Online transfer: check that PKR … arrived before the food leaves**. **Out for delivery** (or **Handed over** for
pickup) stays grey until a cashier or the hand-over person presses **Transfer received** (API:
`POST /orders/{no}/transfer-received`, permission `bills.manage` or `orders.handover`). Who checked it is saved and logged.
A bill paid in full also counts as checked.

---------------------------------------------------------------------------------------------------

## 6. Settings

| Setting | Default | Meaning |
|---|---|---|
| `ORDERS_ENABLED` | `true` | `false` hides the ordering tools; the chat goes back to cart previews |
| `ORDER_TYPES` | `pickup,dine_in,delivery` | which order types customers may choose |
| `ORDER_KNOWN_DIRECT` | `true` | Known customers' orders go to the kitchen at once (below) |
| `ORDER_AUTO_ACCEPT` | `false` | `true` sends chat orders straight to the kitchen (no Accept step) |
| `DELIVERY_FEE_PKR` | empty | empty = not configured (the restaurant confirms by phone); a number = added to delivery orders. Only for a branch WITHOUT delivery areas: areas set their own fee ([DELIVERY.md](DELIVERY.md)) |
| `MIN_DELIVERY_ORDER_PKR` | empty | empty = no minimum |
| `PAYMENT_CHOICES` | `cash,card,online` | the ways of paying the chat offers for pickup and delivery |
| `PAYMENT_ONLINE_DETAILS` | empty | the account customers send online transfers to; empty = staff give it when they call |
| `ORDER_PICKUP_MIN_LEAD_MINUTES` | `20` | a later pickup must be at least this many minutes away |
| `ORDER_PICKUP_MAX_HOURS` | `12` | and at most this many hours ahead |
| `STAFF_ACCESS_CODE` | empty | code to open the staff app |
| `STAFF_API_KEY` | empty | if set, `/orders` needs the header `X-Staff-Key` |
| `STAFF_REFRESH_SECONDS` | `10` | how often the staff screens refresh themselves; `0` = only when you click |

---------------------------------------------------------------------------------------------------

## 7. Putting it online

**Customer chat (Streamlit Cloud).** Placing orders means the chat now WRITES to the database. In Atlas, edit the app's user
(DEPLOY.md 1.1) and add `readWrite` on these collections of `urban_tandoor`: `orders`, `counters`, `branch_stock`. Keep `read` on the
whole database and `readWrite` on `chat_sessions`. Add the order settings from section 1 to the app's Secrets.

**Staff app.** Deploy it as a **second** Streamlit app from the same repository with **Main file path** `staff_app.py`.
* Give it its own Atlas user with `readWrite` on `orders`, `counters`, `branch_stock`, `stock_movements` and `read` on the rest.
* **Set `STAFF_ACCESS_CODE`** in its Secrets. Without it anyone with the link can accept and cancel orders.
* Streamlit Cloud apps sleep when unused; open the staff app at the start of each shift.

---------------------------------------------------------------------------------------------------

## 8. Concepts used here (worth knowing)

* **Service layer.** `app/orders.py` holds every rule. The API, chat and staff app are thin "doors" onto it, so they can never disagree.
* **Atomic conditional update.** `update_one({"_id": X, "available": {"$gte": 0.5}}, {"$inc": {"available": -0.5}})` checks and changes in
  ONE database operation, so two customers cannot both pass the check before either one subtracts. This is how MongoDB handles
  "the last portion" without locks.
* **Compensation instead of a transaction.** If the third ingredient fails, we give back the first two ourselves. (Atlas also supports
  multi-document transactions; the in-memory test database does not, and for a few ingredients compensation is simpler to read.)
* **Idempotency.** An operation that is safe to repeat. The client key turns "place order" into one, which is what makes double clicks harmless.
* **State machine.** `TRANSITIONS` in `app/orders.py` lists every allowed move. Anything else is refused with a clear message, so an order
  can never jump from `PENDING` straight to `COMPLETED`.
* **Two-step confirmation for AI actions.** The model drafts; a person confirms; the code checks that the confirmation really came after the
  draft. Use this pattern whenever an AI does something that costs money or cannot be undone.

---------------------------------------------------------------------------------------------------

## 9. Important limits (read before using real data)

* **Re-running `python -m app.ingest` resets `branch_stock`** to the numbers in the JSON file, which wipes live reservations and consumption.
  Once real orders exist, change stock through the API (`PATCH /branch-stock/...`) instead, and never use `--prune` (it would also delete
  the `ORDER_CONSUMPTION` rows in `stock_movements`).
* **Bills, payments, tips, discounts and Day Close** are in BILLING.md (Phase 3); **staff logins, roles, the activity log and
  reports** are in STAFF.md (Phase 4). Payments are recorded on bills by staff; no online payment gateway is connected.
* **Taxes are still not configured** (your RULE005); totals are subtotals plus the delivery fee when one is set.
* **Orders contain personal data** (name, phone, address). Keep the Atlas password safe, set the staff access code online, and do not
  export orders to public places.
* **Stock status** (`stock_status`, `suggested_buy`) is not recalculated after each order; the numbers that matter (`available`,
  `reserved`, `on_hand`, `consumed`) are.

## 10. Files

```
app/orders.py            all order rules: checking, pricing, stock, numbers, statuses   <- start reading here
app/routers/orders.py    /orders API
app/indexes.py           + indexes for orders (unique client_key)
app/config.py            + order settings
chatbot/tools.py         + review_order, place_order, my_orders, cancel_order
chatbot/agent.py         + ordering rules in the prompt; counts customer messages; saves order numbers with the chat
chatbot/cart.py          + ingredient_totals() used to reserve stock
streamlit_app.py         + "Your orders" in the sidebar
staff_app.py             NEW: the staff app
tests/test_orders.py, tests/test_chatbot_orders.py   42 new tests
```

## Straight to the kitchen

```
customer confirms ─► known customer, or a guest at a table with its PIN ─► kitchen screen ─► ticket prints
                 └─► first order from this number ─► waits under "New" ─► staff call and press Accept ─► kitchen
```

Known = a **finished** order from this phone number before (`goes_direct` in `app/orders.py`). These orders still wait for a person:
an order cancelled or rejected in the last 30 days, a third order on one day, a very large order (docs/PROTECTION.md). Orders placed
before Start Day go to the kitchen when the day is started. Each branch can switch it off: **Store settings > Printing**.
`ORDER_KNOWN_DIRECT` is only the start value.
