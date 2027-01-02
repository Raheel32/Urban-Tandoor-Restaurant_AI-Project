# Staff logins, roles, activity log and reports (Phase 4)

Phase 4 answers four questions a real restaurant asks every day:

| Question | What answers it |
|---|---|
| **Who is using the staff app?** | Everyone logs in with their **own username + PIN** |
| **What are they allowed to do?** | Their **role** (admin, manager, cashier, customer care, host, waiter, kitchen; docs/ROLES.md) and its **permissions** |
| **Who did what, and when?** | The **activity log**: every order, booking, bill, payment, void and Day Close action |
| **How is business going?** | **Reports**: sales, best sellers, orders, bookings, discounts/voids, Day Close, staff (CSV download) |

```
                ┌──────────── staff_app.py ────────────┐      ┌──────────── API ────────────┐
 username + PIN │ login form  ─► screens for your role │      │ POST /auth/login ─► token    │
                └──────────────────┬───────────────────┘      └──────────────┬───────────────┘
                                   │  same rules                             │
                       app/staff.py  (who are you? may you? approvals)
                                   │
        app/orders.py · reservations.py · bills.py · days.py   ──► write  activity_log
                                   │
                       app/reports.py  (reads orders, bills, reservations, days, activity_log)
```

As before, the **rules live in one place** (`app/staff.py`, `app/activity.py`, `app/reports.py`). The staff app and the API
are only "doors" that call them.

---------------------------------------------------------------------------------------------------

## 1. The ideas, explained simply

### 1.1 Login = "who are you?"  Permission = "may you do this?"
These are two different checks, and beginners often mix them up:

* **Authentication** (login) proves *who* you are: username + PIN.
* **Authorization** (permission) decides *what* you may do: a cashier may take payments, but not approve a void.

In this project a **role** is just a named list of **permissions**:

```
cashier = [orders.view, orders.accept, orders.handover, bills.manage, payments.take, day.start, ...]
```

The code never asks "is this person a cashier?". It asks "does this person have `bills.manage`?". That is why an admin
can change what a role may do without touching any code.

### 1.2 Why a PIN is never saved as text
If the database stored `"PIN": "5791"` and someone saw a backup, every PIN would be stolen. So we store a **hash**:

```
stored = PBKDF2-HMAC-SHA256( PIN, salt = 16 random bytes, rounds = 200,000 )
```

* A hash works only one way: from the PIN you get the hash, but from the hash you cannot get the PIN back.
* The **salt** is different for every person, so two people with PIN `5791` get completely different hashes.
* **200,000 rounds** make each guess slow. That is fine for one login, but painful for someone trying millions of guesses.
* To check a PIN we hash what was typed with the same salt and compare the two results with `hmac.compare_digest`. That
  comparison takes the same time whether the first character is wrong or the last one, so timing gives nothing away.

All of this uses Python's built-in `hashlib`, so there is nothing extra to install.

### 1.3 Lockout
A 4-digit PIN has only 10,000 possibilities. After **5 wrong PINs in a row** the account locks for **15 minutes**, and a
manager can unlock it straight away by setting a new PIN. Wrong PINs typed for an *approval* count too, so you cannot guess
a manager's PIN at the discount box.

### 1.4 Approvals without sharing PINs
Discounts, voids and taking cash out need a manager. There are two ways:

1. **The manager is logged in.** The screen says "✅ Approved by you", and there is nothing to type.
2. **A cashier is logged in.** The manager walks over and types **their own** username and PIN into the box on the
   cashier's screen. The PIN is checked once and then removed from memory. The cashier never learns it.

The bill and day services only accept a real `Approval` (made by `app/staff.py` after one of those checks). Typing a name
is no longer enough, so an approval cannot be faked through the API either.

### 1.5 Tokens (API only)
The API has no screens, so after `POST /auth/login` you get a **token**: a long random string. You send it with every
request as `Authorization: Bearer <token>`. It is valid for 8 hours (one shift). The database keeps only a SHA-256 hash of
the token, so a database leak gives no working tokens. Logging out, changing a PIN, changing someone's role or switching
an account off cancels that person's tokens at once.

### 1.6 The activity log
Every service writes one line **after** a change succeeds:

```json
{"at": "2026-12-10T20:15:03+05:00", "action": "bill.void", "by": "Sana Khan", "branch_id": "UTG-KHI-001",
 "ref": "BILL-2026-00012", "detail": "Wrong order billed, approved by Asif Ali; refunded PKR 840"}
```

Because the services write it (not the screens), the log is the same whether the change came from the staff app, the API
or the chatbot. If writing the log fails, the real action still goes through: losing a log line is better than losing a
payment. Nothing in the app can edit or delete log lines.

---------------------------------------------------------------------------------------------------

## 2. Roles and what they may do (defaults)

| Permission | Admin | Manager | Cashier | Host | Waiter | Kitchen |
|---|:-:|:-:|:-:|:-:|:-:|:-:|
| `orders.view`: Today screen | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| `orders.accept`: accept / reject new orders | ✓ | ✓ | | | ✓ | |
| `kitchen.update`: mark ready (Kitchen screen) | ✓ | ✓ | | | | ✓ |
| `orders.handover`: hand over, send out, deliver | ✓ | ✓ | ✓ | | ✓ | |
| `orders.cancel`: cancel an accepted order | ✓ | ✓ | | | | ✓ |
| `floor.manage`: seat, walk-ins, clear tables | ✓ | ✓ | | ✓ | ✓ | |
| `reservations.manage`: book, cancel, no-show | ✓ | ✓ | | ✓ | | |
| `tables.edit`: change a table | ✓ | ✓ | | | | |
| `bills.manage`: make bills, take payments | ✓ | ✓ | ✓ | | ✓ | |
| `discounts.approve` | ✓ | ✓ | | | | |
| `voids.approve` | ✓ | ✓ | | | | |
| `day.start`: Start Day | ✓ | ✓ | ✓ | | | |
| `day.manage`: Day Close (totals, cash in, count, close) | ✓ | ✓ | | | | |
| `cash_out.approve` | ✓ | ✓ | | | | |
| `reports.view` | ✓ | ✓ | | | | |
| `activity.view` | ✓ | ✓ | | | | |
| `staff.manage`: accounts, PINs, roles | ✓ | | | | | |

Each screen needs one permission: New orders `orders.accept`, Kitchen `kitchen.update`, Pickup & delivery
`orders.handover`, Floor `floor.manage`, Reservations `reservations.manage`, Bills `bills.manage`, Day Close
`day.manage`, Today `orders.view`, Reports `reports.view`, Activity `activity.view`, Staff `staff.manage`.

* An admin can change every role except **admin**, which always has everything. That way nobody can lock the restaurant
  out of the Staff screen.
* The **last active admin** cannot be demoted or switched off.
* A person can be limited to some **branches**. Leave the branch list empty to allow every branch.

---------------------------------------------------------------------------------------------------

## 3. Settings (.env)

Nothing is required. These are the defaults:

```ini
# ---- Staff logins (see STAFF.md) ----
STAFF_MIN_PIN_LENGTH=4
STAFF_MAX_FAILED_LOGINS=5
STAFF_LOCK_MINUTES=15
STAFF_TOKEN_HOURS=8
STAFF_IDLE_MINUTES=30
STAFF_PIN_ROUNDS=200000
```

* `STAFF_IDLE_MINUTES`: the staff app logs you out after this long without a click (0 = never). Automatic refreshes do not
  count as clicks, so a kitchen screen that nobody touches will ask for a PIN again.
* `STAFF_ACCESS_CODE` now protects only the **first-run setup page** (before any account exists). After that, logins
  replace it.
* `MANAGER_CODE` is used only while no staff account exists. Once logins are on, approvals use real manager logins.
* `STAFF_API_KEY` still works: `X-Staff-Key: <key>` is the "system" user for back-office scripts, and it may do everything.

---------------------------------------------------------------------------------------------------

## 4. Step by step on your PC (Windows PowerShell)

### Step 1: get the code and run the tests
```powershell
cd "D:\urban tandoor\urban_tandoor_mongo"
git checkout main
git pull
.\.venv\Scripts\Activate.ps1          # your virtual environment
pip install -r requirements.txt       # nothing new, but harmless
pytest -q                             # all tests should pass
```

### Step 2: start the staff app and create the first admin
```powershell
streamlit run staff_app.py --server.port 8502
```
Open http://localhost:8502. Because no account exists yet, you see **"first-time setup"**:

1. Username: `owner` (lowercase letters, digits, `.` `_` `-`; at least 3 characters).
2. Full name: `Raheel` (shown in every history, so use a real name).
3. PIN twice. It must have at least 4 characters and cannot be something easy like `1234` or `1111`.
4. Click **Create admin and log in**.

The app opens with every screen, including **Staff**, **Reports** and **Activity**. If you set `STAFF_ACCESS_CODE`, the
app asks for that code before showing the setup page.

> Prefer the terminal? `python -m app.staff create-admin --username owner --name "Raheel"` asks for the PIN (hidden).

### Step 3: add your team
**Staff** screen → **➕ Add a person**:

| Username | Full name | Role | Branches |
|---|---|---|---|
| `asif` | Asif Ali | manager | (empty = all) |
| `sana` | Sana Khan | cashier | PECHS |
| `imran` | Imran Chef | kitchen | PECHS |
| `ali` | Ali Raza | waiter | PECHS |

Give each person their first PIN. They can change it from the sidebar under **🔑 Change my PIN**.

### Step 4: see roles in action
1. Click **Log out** in the sidebar and log in as `imran`. You see only **Kitchen** and **Today**, and there is no Accept
   button anywhere.
2. Log out and log in as `sana`. You see **Pickup & delivery, Bills, Day Close, Today**.
3. Type a wrong PIN for `ali` five times: the fifth try locks the account. As `owner`: **Staff** → *Change a person* →
   `ali` → *New PIN* → **Set PIN** unlocks it.

### Step 5: an approval with a manager's PIN
1. As `sana`: **Day Close** → **Start Day**. Then **Bills**, bill an order, open **Discount**, enter 10 (%) and click
   **Apply discount**. The error says it needs a manager.
2. Type `asif` and Asif's PIN into **Manager username / Manager PIN** and click **Apply discount** again. The receipt now
   shows the discount, and the bill records *by Sana Khan, approved by Asif Ali*.
3. Log in as `asif` and open a bill's discount box. It says **"✅ Approved by you"**, with nothing to type.

### Step 6: the activity log
As `owner` or `asif`: **Activity**. Pick the day, choose **Bills and payments**, or type a bill number or a person's name.
Logins, failed logins (with "account locked"), new staff and permission changes are there too, under
**Logins and staff**.

### Step 7: reports
As `owner` or `asif`: **Reports**. Choose the dates (the default is the last 7 days) and **This branch** or **All
branches**, then pick a report:

| Report | What you see |
|---|---|
| **Sales by day** | bills paid, cash / card / online, refunds, **net sales**, tips, discounts, a bar chart; average bill, best day |
| **Best-selling items** | quantity, revenue and share of every dish (completed or paid orders) |
| **Orders by type** | pickup / dine-in / delivery: completed, rejected, cancelled, average order, **minutes to accept**, **prep minutes**; why orders were rejected; where they came from (chat / staff / api) |
| **Bookings and covers** | per day: bookings, walk-ins, guests seated, no-shows, cancellations, **no-show %** |
| **Discounts and voids** | every one with who did it and **who approved it**, plus totals per approver |
| **Day Close history** | expected vs counted cash, over/short, to bank, the note |
| **Staff summary** | per person: payments taken, tips, discounts and voids approved, actions, logins |

**Download CSV** opens in Excel or Google Sheets. Sales follows the same rules as Day Close: a payment counts on the day it
was taken, a refund on the day it was given, and tips are kept apart from sales. On a closed day, the report's net sales
and tips equal the Day Close numbers (a test checks this).

---------------------------------------------------------------------------------------------------

## 5. The API with logins (PowerShell)

Start the API: `uvicorn app.main:app --reload`, then open http://127.0.0.1:8000/docs. The **Staff login**, **Staff
accounts**, **Activity log** and **Reports** sections are new.

```powershell
# 1. log in -> token
$login = Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/auth/login `
         -ContentType "application/json" -Body '{"username": "asif", "pin": "YOUR-PIN"}'
$h = @{ Authorization = "Bearer $($login.token)" }
$login.permissions                       # what you may do

# 2. use it
Invoke-RestMethod -Uri "http://127.0.0.1:8000/orders?branch_id=UTG-KHI-001" -Headers $h
Invoke-RestMethod -Uri "http://127.0.0.1:8000/reports/sales?branch_id=UTG-KHI-001" -Headers $h
Invoke-WebRequest -Uri "http://127.0.0.1:8000/reports/items?format=csv" -Headers $h -OutFile items.csv
Invoke-RestMethod -Uri "http://127.0.0.1:8000/activity?action=bill." -Headers $h

# 3. a cashier's discount, approved with the manager's username + PIN
$body = '{"kind": "percent", "value": 10, "reason": "Regular guest", "approver_username": "asif", "approver_pin": "YOUR-PIN"}'
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/bills/BILL-2026-00001/discount `
                  -ContentType "application/json" -Body $body -Headers $cashierHeaders

# 4. log out (the token stops working)
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/auth/logout -Headers $h
```

| Answer | Meaning |
|---|---|
| `401` | Not logged in, or the token expired. Log in again. |
| `403` | Logged in, but your role may not do this, or the branch is not yours. |
| `423` | Account locked after too many wrong PINs. |

**Until the first staff account exists, the API stays open** (or needs only `X-Staff-Key` if `STAFF_API_KEY` is set),
exactly as in Phases 1-3. Creating the first account switches logins on, for the API too.

Endpoints: `POST /auth/login`, `POST /auth/logout`, `GET /auth/me`, `POST /auth/pin`; `GET/POST /staff/users`,
`PATCH /staff/users/{username}`, `POST /staff/users/{username}/pin`, `GET /staff/roles`, `PUT /staff/roles/{role}`,
`GET /staff/permissions`; `GET /activity`; `GET /reports`, `GET /reports/{name}?branch_id=&date_from=&date_to=&format=csv`.

---------------------------------------------------------------------------------------------------

## 6. Rescue from the command line

```powershell
python -m app.staff list                                   # everyone, with role and active/inactive
python -m app.staff reset-pin --username owner             # forgot the admin PIN / locked out: new PIN, account unlocked
python -m app.staff create-admin --username boss --name "Second Admin"
```
These use the same `.env` (MONGODB_URI), so they work on the live database too. Only people who already hold the database
password can run them.

---------------------------------------------------------------------------------------------------

## 6a. Live: 🔔 sound alerts and the kitchen tablet

**Sound alerts.** Whatever screen is open, the staff app checks for news every `STAFF_REFRESH_SECONDS` (10):

| Who hears it | When | Sound |
|---|---|---|
| people who can **accept** orders | a new order is waiting for Accept | ding-dong (twice) + pop-up |
| the same | that order is *still* waiting after `STAFF_ALERT_REPEAT_SECONDS` (120) | rings again, until someone accepts |
| **kitchen-only** accounts (the tablet) | an order arrives in the kitchen (accepted, or `ORDER_AUTO_ACCEPT=true`) | ding-dong + pop-up |
| people who manage **bookings / the floor** | a customer booked a table in the chat or app | one soft tone + pop-up |

* Right after logging in, orders that are already there do **not** ring (only new ones do).
* **Browsers only play sound after you tap the page once.** Logging in counts. If you don't hear anything, press
  **▶ Test** next to the **🔔 Sound** switch once. The switch mutes this screen only. The pop-ups still show.
* Turn the volume up on the PC or tablet. Keep the staff app open in a tab: a closed tab cannot ring.

**The kitchen tablet.** A screen made for a tablet on the kitchen wall:

1. On the tablet (same Wi-Fi as the PC), open `http://<PC address>:8502/?screen=kitchen`.
   Find `<PC address>` with `ipconfig` → "IPv4 Address", and start the staff app with
   `streamlit run staff_app.py --server.port 8502 --server.address 0.0.0.0`.
2. Log in with a **kitchen** account (make one on the Staff screen, role *kitchen*). The sidebar starts closed and the
   **Kitchen display** opens.
3. Each order is a big tile, oldest first. The coloured edge shows the cooking time against the estimate:
   🟩 on time, 🟧 75% of the estimate gone, 🟥 late. One big **✅ Ready** button. "Still to make" adds up every dish
   still cooking, so the cook can make all the biryani in one go.
4. Tap **▶ Test** once after logging in, so the tablet is allowed to play sound.

The tablet logs out only after `STAFF_TABLET_IDLE_MINUTES` (720 = 12 hours) without a tap, not the normal 30 minutes,
so a quiet hour does not leave it on a login screen. Anyone can open `?screen=kitchen`, so use it only on the kitchen
tablet. The same **Kitchen display** is also in the sidebar on any PC.

---------------------------------------------------------------------------------------------------

## 7. Putting it online

* **Staff app Atlas user:** add `readWrite` on `staff_users`, `staff_roles`, `staff_sessions` and `activity_log`.
  Reports only read collections the staff app already uses.
* **Chat app Atlas user:** add `readWrite` on `activity_log` (orders and bookings placed in chat are logged). If you leave
  it out, chat still works: the failed log write is only noted in the server log.
* Deploy, open the staff app **once yourself** and create the admin straight away. Until then, anyone with the link
  (and `STAFF_ACCESS_CODE`, if set) could create the first admin. **Keep `STAFF_ACCESS_CODE` set** for that reason.
* The API: once an account exists, every staff endpoint needs a login. Keep `STAFF_API_KEY` long and secret: it may do
  everything.

---------------------------------------------------------------------------------------------------

## 8. What changed in the code

```
app/staff.py              NEW  accounts, PIN hashing, lockout, roles/permissions, approvals, API tokens, CLI
app/activity.py           NEW  activity_log: log() and search()
app/reports.py            NEW  sales, items, orders, reservations, approvals, days, staff + to_csv()
app/routers/auth.py       NEW  current_staff / need() dependencies; /auth, /staff, /activity
app/routers/reports.py    NEW  /reports
app/routers/orders.py, reservations.py, billing.py   every endpoint checks its permission and branch; the logged-in
                          name goes into histories; approvals via login or approver_username + approver_pin
app/orders.py, reservations.py, bills.py, days.py     write the activity log; discounts/voids/cash-out accept only a real
                          Approval once logins exist (approved_by_user is saved next to approved_by)
app/money.py              check_approval() kept for the "no accounts yet" mode
app/indexes.py            + ensure_staff_indexes (token expiry TTL, activity indexes, default roles)
app/config.py             + STAFF_* settings
staff_app.py              login / first-admin setup, screens by permission, every button re-checks permission,
                          manager PIN approval boxes, Reports, Activity and Staff screens, Change my PIN, Log out,
                          idle logout
tests/test_staff.py       NEW  39 tests; tests/staffkit.py opens the staff app already logged in
```

**Hiding a button is not security.** The staff app hides what your role may not use, *and* every button's callback checks
the permission again (`guard()`), *and* the API checks it on the server. Only the last two actually protect anything.

---------------------------------------------------------------------------------------------------

## 9. Limits

* Since Phase 5 the data endpoints (`/menu-items`, `/ingredients`, ...) are behind logins too: reading needs a staff
  login, changing needs `catalog.edit`, and stock is read-only there (docs/INVENTORY.md). `/search`, `/availability` and
  `/health` stay public.
* There are six fixed roles. You can change what each one may do, but you cannot add a seventh.
* The staff app keeps a login in the browser tab's session. Refreshing the page (F5) logs you out on purpose.
* No "forgot PIN" email or SMS: a manager or the command line sets a new PIN.
* The activity log grows forever. At about 1,000 actions a day that is roughly 100 MB a year, which is fine for Atlas. Add a
  TTL index if you want to keep only, say, 2 years.
* Reports read live data. They are fast for a restaurant's volume, but for many years of data you would pre-compute daily
  totals instead.
