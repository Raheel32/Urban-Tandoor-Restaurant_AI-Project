# Inventory and purchasing (Phase 5)

Phase 5 closes the stock loop. Before it, every completed order used up ingredients, but nothing ever put stock back. Now:

| Question | What answers it |
|---|---|
| **What do we have right now?** | the **Stock** screen: every ingredient, OK / low / out, its value, and the dishes it affects |
| **What went in the bin?** | **wastage** with a reason; big losses need a manager |
| **Does the system match the shelves?** | a **blind stock count**, approved by a manager |
| **What should we buy?** | **suggested purchase orders** per supplier, approved by a manager, sent, then received |
| **What did all this cost?** | **reports**: stock value, wastage, purchases, ingredient usage, food cost per dish |

```
              supplier                        kitchen                         customers
                 │                               │                                │
   purchase order│  delivery (GRN)               │ wastage / correction           │ order placed      order completed
  DRAFT→APPROVED→│SENT→PARTIAL→RECEIVED          │ (manager above PKR 2,000)      │ (held)            (used)
                 ▼                               ▼                                ▼                   ▼
        ┌──────────────────────────────── branch_stock (one row per ingredient per branch) ─────────────────────────┐
        │   on_hand  =  what is on the shelf          reserved = held for open orders       available = on_hand - reserved │
        └──────────────────────────────────────────────────────────────────────────────────────────────────────────┘
                 │ every change also writes one line in stock_movements (MOV-2026-000001 …)
                 ▼
        stock count (blind) ── manager approves ──► COUNT_ADJUSTMENT: stock set to what was counted
```

The rules live in **`app/inventory.py`**. The staff app (`staff_app.py`) and the API (`app/routers/inventory.py`) only
call them, the same pattern as every earlier phase.

---------------------------------------------------------------------------------------------------

## 1. The ideas, explained simply

### 1.1 On hand, reserved, available
Three numbers describe each ingredient at each branch:

* **on hand**: what is physically on the shelf. A stock count checks this number.
* **reserved**: part of on hand that is already promised to orders that are placed but not finished. This has worked since
  Phase 1: placing an order *holds* its ingredients, so two customers can never both get the last portion.
* **available** = on hand − reserved: what can still be sold, wasted or promised.

**Dishes are made from *available*.** That is why the chatbot and the staff screens say "sold out" as soon as an
ingredient's available amount is too small. You can see this on the Stock screen under *Dishes affected by stock*.

### 1.2 Every change leaves a movement
A stock number on its own can't tell you *why* it is what it is. So every change writes one line in `stock_movements`:

| Type | When | Sign |
|---|---|---|
| `RECEIPT` | a supplier delivery (`GRN-2026-000001`) | + |
| `WASTAGE` | spoiled, expired, dropped, cooking mistake, returned by guest | − |
| `ADJUSTMENT` | a correction with a reason (entry mistake, found extra stock, stock missing, moved to the other branch) | ± |
| `COUNT_ADJUSTMENT` | the difference found by an approved stock count | ± |
| `ORDER_CONSUMPTION` | an order was completed (written by `app/orders.py`) | − |

Each line keeps the quantity, the **unit cost and value at that moment**, who did it and who approved it. On the Stock
screen, *History of one ingredient* shows them.

### 1.3 Nothing can go below zero (except a count)
Every decrease is **one conditional update**: "take 2 kg *only if* at least 2 kg is available". If two people waste the
last kilo at the same moment, only one succeeds. You can't waste stock that is held for an open order; the message tells
you how much is held.

A **stock count** is the only exception. If the shelf is empty, it is empty, whatever the system thought.

### 1.4 Approvals above PKR 2,000
Small everyday wastage is recorded straight away. Anything worth more than `INV_APPROVAL_PKR` (default 2,000) needs a
manager, through the same Phase 4 approval used for discounts: the manager is logged in, or types their username and PIN on
the kitchen's screen. A manager also approves every **purchase order** and every **stock-count result**.

### 1.5 Average cost
When a delivery arrives at a new price, the unit cost becomes the **weighted average** of what was on the shelf and what
just arrived:

```
3.62 kg on the shelf at PKR 2,600  +  10 kg delivered at PKR 2,800
new unit cost = (3.62 × 2600 + 10 × 2800) / 13.62 = PKR 2,746.84
```
Stock value, wastage value and food cost then follow real purchase prices.

### 1.6 A blind stock count
The people counting **never see the expected number**. If they could, they would tend to write it down instead of really
counting. This is the same idea as the Day Close cash count. The manager then sees *expected vs counted*, the difference
and its value, and approves. Only then is stock set to the counted amounts. Items nobody counted are left alone. Only one
count can be open per branch.

### 1.7 Re-loading the JSON keeps live stock
`python -m app.ingest` still updates the **menu side** from the JSON files: items, prices, recipes, deals, ingredients
and suppliers. Stock is different. Once you receive deliveries and count stock, **the database is the truth** and the
JSON is an old snapshot. So `branch_stock` and `stock_movements` are **seed-only**: new rows are added, but existing rows
are never changed, even with `--prune`.

To deliberately start stock over from the JSON (for example on a fresh demo), run
`python -m app.ingest --reset-stock`. It asks you to type `RESET` first.

---------------------------------------------------------------------------------------------------

## 2. Who may do what (defaults)

| Permission | Admin | Manager | Kitchen | Cashier | Host | Waiter |
|---|:-:|:-:|:-:|:-:|:-:|:-:|
| `inventory.view`: Stock screen, deliveries, purchase orders | ✓ | ✓ | ✓ | | | |
| `inventory.receive`: book deliveries | ✓ | ✓ | ✓ | | | |
| `inventory.waste`: wastage and corrections | ✓ | ✓ | ✓ | | | |
| `inventory.count`: stock counts | ✓ | ✓ | ✓ | | | |
| `inventory.approve`: big wastage, count results | ✓ | ✓ | | | | |
| `purchasing.manage`: make, send, close purchase orders | ✓ | ✓ | | | | |
| `purchasing.approve`: approve purchase orders | ✓ | ✓ | | | | |
| `catalog.edit`: change menu, ingredients, suppliers through the data API | ✓ | ✓ | | | | |

**Upgrading a Phase 4 database:** the first time the app starts with Phase 5, each existing role receives the *new*
permissions by these defaults, once. Each role remembers which permissions it already knows, so anything an admin
changed before or after the upgrade is never overwritten. You can change all of it on the **Staff** screen.

Screens: **Stock** needs `inventory.view`, **Purchasing** needs `purchasing.manage` *or* `inventory.receive`, and
**Stock count** needs `inventory.count`.

---------------------------------------------------------------------------------------------------

## 3. Settings (.env)

```ini
# ---- Inventory (see docs/INVENTORY.md) ----
INV_APPROVAL_PKR=2000        # wastage / corrections worth more than this need a manager
```

---------------------------------------------------------------------------------------------------

## 4. Step by step on your PC (Windows PowerShell)

### Step 1: update and test
```powershell
cd "D:\urban tandoor\urban_tandoor_mongo"
git checkout main
git pull
.\.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
pytest -q
```

### Step 2: open the Stock screen
```powershell
streamlit run staff_app.py --server.port 8502
```
Log in as a manager or the kitchen and open **Stock**:
* At the top you see the number of ingredients, the **stock value** in PKR, how many are **low** and how many are **out**.
* *Dishes affected by stock* lists every dish with fewer than 10 portions left, and the ingredient that limits it. With the
  demo data, **Mutton Karahi** is low because mutton is low.
* Filter by category or status, or search ("chicken").

### Step 3: record wastage (and see the approval)
Open **🗑️ Record wastage**, choose *Chicken boneless*, quantity **1**, reason *Spoiled*, and click **Record wastage**.
That is PKR 1,100, so no approval is needed.

Now try **5** kg *Expired* (PKR 5,500). The kitchen gets an error, because it needs a manager. Asif types `asif` and his PIN
into the two boxes, and it goes through. The movement saves *by Imran Chef, approved by Asif Ali*.

**✏️ Correct stock** works the same way, but can **add** too, for example when you find a forgotten box.

### Step 4: buy what is low
Log in as the manager and open **Purchasing**:
1. **To order** groups the low items by supplier. The quantity brings each item back up to its *target*, minus anything
   already on order. Click **Make draft purchase orders from these**.
2. Open a draft. Change quantities or prices if needed, then click **Save draft** and **Approve**.
3. The order now shows as text, ready to copy into WhatsApp or an email to the supplier. Click **Mark as sent to supplier**.

### Step 5: receive the delivery (the kitchen)
When the delivery arrives, the kitchen opens **Purchasing** and the order. Under **Receive what arrived**, each line
already shows what is still to come. Change any line that differs (short delivery, a new price), add the invoice number
as a note, and click **Book delivery**.
* Everything arrived → the order is **Received**.
* Part arrived → it is **Part received** and stays open for the rest. If the rest is never coming, a manager clicks
  **Close (rest is not coming)** with a reason.

If something arrives without an order, use **📦 Delivery without a purchase order**.

### Step 6: count the stock
The kitchen opens **Stock count**, chooses *Meat* (or All), and clicks **Start count**. For each shelf they type what is
really there and click **Save counts**. Several people can count different shelves; the last number typed for an item is
the one that counts. **They never see the expected numbers.**

The manager opens the same screen and sees **Manager review**: expected, counted, difference and value per item, and the
net value. They click **Approve and update stock**, and stock is set to the counted amounts (one `COUNT_ADJUSTMENT` per
difference). They can also **Cancel count**, which changes nothing.

### Step 7: reports
**Reports** has five new reports. Each one can be downloaded as CSV.

| Report | What you see |
|---|---|
| **Stock value** | per category: items, value, low, out (the stock right now) |
| **Wastage and corrections** | every wastage, correction and count difference with value, who did it and who approved it; wastage by reason |
| **Purchases** | every delivery with value; per supplier; what open orders still have to bring |
| **Ingredient usage** | what completed orders used, with value, and **food cost % = ingredients used ÷ net sales** |
| **Food cost per dish** | recipe cost at today's prices vs selling price, and the margin. Restaurants usually aim for about 28-35% |

> The demo recipes are invented, so some dishes show a very high food cost (for example Beef Biryani at about 95%). With
> real recipes and prices, this report shows which dishes earn money and which do not.

---------------------------------------------------------------------------------------------------

## 5. The API (PowerShell)

```powershell
$login = Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/auth/login -ContentType "application/json" `
         -Body '{"username": "imran", "pin": "YOUR-PIN"}'
$h = @{ Authorization = "Bearer $($login.token)" }

# stock, only the low items
Invoke-RestMethod -Uri "http://127.0.0.1:8000/inventory/UTG-KHI-001?status=REORDER" -Headers $h

# wastage (add "approver_username" and "approver_pin" of a manager if it is worth more than PKR 2,000)
$body = '{"ingredient_id": "ING001", "qty": 1, "reason": "Spoiled"}'
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/inventory/UTG-KHI-001/wastage -Headers $h `
                  -ContentType "application/json" -Body $body

# receive against a purchase order
$body = '{"lines": [{"ingredient_id": "ING004", "qty": 12}]}'
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/purchase-orders/PO-2026-000001/receive -Headers $h `
                  -ContentType "application/json" -Body $body
```

| Endpoint | What it does |
|---|---|
| `GET /inventory/{branch_id}` | stock (`?category=`, `?status=OK\|REORDER\|OUT`, `?search=`) |
| `GET /inventory/{branch_id}/dishes` | dishes sold out or low because of stock |
| `GET /inventory/{branch_id}/movements` | history (`?ingredient_id=`, `?type=`, dates) |
| `POST /inventory/{branch_id}/wastage` · `/adjustments` · `/deliveries` | wastage, corrections, deliveries without an order |
| `POST /stock-counts` · `PUT /stock-counts/{no}/lines` · `POST …/finish` · `…/cancel` | stock counts. `GET` shows expected amounts only to `inventory.approve` |
| `GET /purchase-orders/suggestions/{branch_id}` · `POST /purchase-orders/from-suggestions` | what to buy |
| `POST /purchase-orders` · `PATCH /{no}` · `POST /{no}/approve` · `/send` · `/receive` · `/close` · `GET /{no}/text` | the purchase order cycle |

**The old data API now needs logins too.** Reading `/menu-items`, `/ingredients`, … needs any staff login. Changing them
needs `catalog.edit`. **`/branch-stock` and `/stock-movements` are read-only**: stock changes only through the
endpoints above, so every change follows the rules and leaves a movement. `POST /admin/reindex` needs `catalog.edit`.
Until the first staff account exists, everything stays open, as before.

---------------------------------------------------------------------------------------------------

## 6. Putting it online

* **Staff app Atlas user:** add `readWrite` on `deliveries`, `purchase_orders`, `stock_counts`, `count_locks` and
  `stock_movements`, and keep `readWrite` on `branch_stock`.
* **Chat app user:** nothing new. It already updates `branch_stock` and `stock_movements` when orders are placed and
  completed.

---------------------------------------------------------------------------------------------------

## 7. What changed in the code

```
app/inventory.py            NEW  stock view, wastage, corrections, deliveries (average cost), purchase orders, blind counts
app/routers/inventory.py    NEW  /inventory  /stock-counts  /purchase-orders
app/reports.py              + stock, wastage, purchases, usage, food_cost
app/staff.py                + 8 permissions; roles receive new permissions once, an admin's choices are kept
app/orders.py               completed orders record unit cost and value; stock status kept up to date
app/ingest.py               branch_stock and stock_movements are seed-only; --reset-stock
app/routers/crud.py         logins + catalog.edit; branch_stock and stock_movements are read-only
app/schemas.py              stock movements may carry unit_cost_pkr, value_pkr, by, approved_by
app/indexes.py, activity.py, config.py, main.py      indexes, activity labels, INV_APPROVAL_PKR, routers
staff_app.py                Stock, Purchasing and Stock count screens; 5 new reports
tests/test_inventory.py     NEW  27 tests
```

---------------------------------------------------------------------------------------------------

## 8. Limits

* **Transfers between branches** are recorded as two corrections, one at each branch, with the reason *Moved to the
  other branch*. There is no single "transfer" document.
* **No expiry dates or batches.** Stock is one number per ingredient per branch, not per delivery.
* **Prep items** (dough, marinades) are ingredients in their own right. Making them does not use up the raw ingredients.
* **Purchase orders are not emailed.** You copy the text into WhatsApp or email.
* **Average cost under load:** two deliveries of the same ingredient booked in the same second can average the price
  slightly differently. Quantities are always exact.
* If the app stops in the middle of approving a stock count, that count stays in a *finishing* state. Movements already
  written are correct. Check the count's history and cancel it in the database if needed.
