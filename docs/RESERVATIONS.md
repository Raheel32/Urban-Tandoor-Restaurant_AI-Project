# Tables and reservations (Phase 2)

Guests can now **book a table from the chat**, and staff get a **Floor** screen (every table, live) and a **Reservations**
screen (bookings by day, phone bookings). Late bookings become **no-shows** automatically, and a table can never be booked twice.

```
 GUEST (chat)                               STAFF (staff_app.py)                         API
 "table for 4 tomorrow 8 pm, PECHS"         Floor: 🟢 free  🟡 reserved soon  🔴 occupied   /tables, /reservations
   └─ check_tables ─► review_booking          Seat · No-show · Clear table · Seat walk-in
        "Shall I book it?"  ── "yes" ──►     Reservations: by day · Seat · Cancel · New booking
                            confirm_booking ─────► reservations ◄──── app/reservations.py (ALL the rules)
                                                        │
                                                        └─► table_slots (15-minute locks: no double booking)
```

---------------------------------------------------------------------------------------------------

## 1. Set it up (5 minutes)

No new packages. In PowerShell, in the project folder:

```powershell
.venv\Scripts\activate
git pull                                   # or copy the new files in
pytest -q                                  # 283 tests should pass
```

Add these lines to your `.env` (also in `.env.example`). The values shown are the defaults, so you can leave them out:

```ini
# ---- Tables and reservations ----
RESERVATIONS_ENABLED=true          # the chatbot may book tables
RES_SLOT_MINUTES=30                # bookings start at :00 and :30
RES_STAY_MINUTES=60,90,120         # how long a table is kept: up to 2 guests, 3-4 guests, 5 or more
RES_GAP_MINUTES=15                 # cleaning time after each booking
RES_GRACE_MINUTES=15               # later than this = no-show, the table is released
RES_MIN_LEAD_MINUTES=30            # guests book at least this far ahead (staff can book for right now)
RES_MAX_DAYS_AHEAD=30
RES_MAX_PARTY=12                   # bigger groups are asked to call (staff can book any size)
RES_NO_SHOW_LIMIT=0                # 0 = no number is ever blocked. 2 = after 2 no-shows in 90 days the number must book through staff
RES_RESERVED_SOON_MINUTES=60       # the floor shows a table as "reserved soon" this early; guests can be seated this early
```

**The tables are created for you** the first time the API, the chat or the staff app starts (or when you run the ingest),
from your branch data:

| Branch | Tables | Seats | Created as |
|---|---:|---:|---|
| PECHS | 18 | 72 | 18 tables of 4 |
| Gulshan-e-Iqbal | 24 | 112 | 16 tables of 4, then 8 tables of 6 (tables 17 to 24) |

Change any table later with `PATCH /tables/{table_id}` (seats, label, area, or `"active": false` to take it out of use).
Creating tables never overwrites your changes.

---------------------------------------------------------------------------------------------------

## 2. Try the whole flow

Run the chat (`streamlit run streamlit_app.py`) and the staff app (`streamlit run staff_app.py --server.port 8502`).

**In the chat:**
1. *"Is there a table for 4 at PECHS tomorrow at 8 pm?"* → yes, or a list of free times nearby. Nothing is booked.
2. *"Book it. Ali Khan, 0300 1234567"* → a summary (branch, day and date, time, guests, masked phone, "held for 15 minutes")
   and *"Shall I book this table?"*. **Not booked yet.**
3. *"Yes"* → a booking number such as `RES-2026-000001` and the time to arrive by. The sidebar shows **📅 Your bookings**.
4. Also try: 13 guests (asked to call), 7:15 pm (bookings start every 30 minutes), 10 minutes from now (book 30 minutes ahead),
   *"cancel my booking"*.

**In the staff app:**

5. **Reservations** → pick tomorrow → the booking is there. **New booking** takes a phone booking: as soon as staff enter the
   date, time and number of guests, only the **free tables of the right size** are shown as cards (4 guests → 4-seat tables,
   5 or 6 guests → 6-seat tables). Click **Book here** on the table you want, or **Book (system picks the table)**.
6. **Floor** → a booking turns 🟡 **Reserved soon** an hour before → **Seat** when the guests arrive (🔴 Occupied) →
   **Clear table** when they leave (🟢 Free, and the rest of their time is released for others).
7. **Seat walk-in guests** → number of guests → the free tables of that size are shown → **Seat here**, or let the system pick.
8. Place a **dine-in order** for that table (chat or staff): it is attached to the seated booking (`order_nos`), ready for the bill in Phase 3.

**With the API** (http://127.0.0.1:8000/docs, or PowerShell):
```powershell
Invoke-RestMethod "http://127.0.0.1:8000/reservations/availability?branch=PECHS&date=2026-12-12&time=20:00&party_size=4"

$body = '{"branch":"PECHS","date":"2026-12-12","time":"20:00","party_size":4,"guest_name":"Ali Khan","phone":"03001234567"}'
Invoke-RestMethod -Method Post http://127.0.0.1:8000/reservations -ContentType "application/json" -Body $body

Invoke-RestMethod "http://127.0.0.1:8000/tables/floor/UTG-KHI-001"
```

---------------------------------------------------------------------------------------------------

## 3. The life of a booking

| Status | Meaning | Next | What happens to the table |
|---|---|---|---|
| `BOOKED` | confirmed, guests not here yet | **Seat**, **No-show**, **Cancel** (reason) | its time is locked |
| `SEATED` | guests at the table (bookings and walk-ins) | **Clear table** | locked until they leave |
| `COMPLETED` | guests left | – | the rest of the time is released |
| `NO_SHOW` | not arrived within the grace period (automatic, or staff) | – | released |
| `CANCELLED` | cancelled by the guest (in chat) or staff | – | released |

Times used for one booking at 19:30 for 4 guests: stay 90 min (19:30 to 21:00) + 15 min cleaning = table locked until **21:15**.
The next booking on that table can start at 21:30.

---------------------------------------------------------------------------------------------------

## 4. Rules the code enforces

* **No double booking, ever.** A booking takes its table's time as 15-minute "slot locks" (`table_slots`). Each lock's `_id` is
  table + time, and MongoDB refuses a second document with the same `_id`. If any slot is taken, the booking takes nothing and
  tries the next suitable table.
* **The right table.** The smallest free table that fits. For bigger parties, 2 to 6 *neighbouring* free tables are joined
  (PECHS: 10 guests get tables 1 + 2 + 3).
* **Only what the guest said.** In the chat, the date, time, number of guests and a chosen length must appear in the
  guest's own recent messages (English or Roman Urdu: "kal raat aath baje chaar log" works). Otherwise `check_tables` and
  `review_booking` refuse and tell the AI which question to ask (`chatbot/booking_guard.py`). This stops the AI from
  inventing "2 guests, today, 20:00" when the guest only named a branch.
* **The guest may choose the length:** 60, 90 or 120 minutes (`RES_STAY_CHOICES`); without a choice it goes by group size
  (`RES_STAY_MINUTES`). "The table is yours for N minutes" and "given away if you are more than 15 minutes late" are two
  different numbers, and the AI is told never to mix them up.
* **Logged in to the app?** The account's name and number are used; the guest is not asked again.
* **The guest must confirm.** `review_booking` only checks and shows the summary. `confirm_booking` is refused unless the guest
  replied after the review, exactly like orders.
* **Time rules:** on the :00/:30 grid, not in the past, at least 30 minutes ahead and at most 30 days ahead (guests; staff may
  book for right now), 1 to 12 guests (staff: any size the branch can seat).
* **No-shows without a scheduler.** Every time anyone looks at tables or books, bookings more than 15 minutes late are marked
  `NO_SHOW` first and their tables are freed ("lazy expiry"). `POST /reservations/expire-no-shows` does the same on demand.
* **Repeat no-shows.** A phone number with 2 no-shows in the last 90 days cannot book in the chat; the bot asks them to call.
* **Seating early** is allowed up to 60 minutes before, but only if the table is free until the booking starts.
* **Walk-ins** get a table that is free for their whole stay and not occupied by an open dine-in order.
* **Staff table picker:** only free tables of the best-fitting size are offered. If every table of that size is taken, the next
  size up is shown with a note (e.g. "No 4-seat table is free at 20:00. These 6-seat tables are free"). If no single table seats
  the party, groups of neighbouring tables that can be joined are offered instead.
* **Dine-in orders** must use a table that exists and is in use; they are linked to the guests seated there.
* **Guests can only see and cancel their own bookings** (made in their chat), and only while `BOOKED`.
* **Numbers never repeat:** `RES-2026-000001`, from the same self-repairing counter as orders (`app/numbering.py`).

---------------------------------------------------------------------------------------------------

### The guests' table map

Guests can pick their own table on the **website** (Branches → Book a table) and in the **ordering app** (Book table). It is
optional: *Any free table* lets the system choose. The map lists the tables by number; it is not a drawing of the room.

| Tile | Meaning |
|---|---|
| green | free at that time and right for the group |
| crossed out | booked, or guests are sitting there |
| dashed | too small, or kept for bigger groups while a smaller table is free |

Groups that need several tables cannot pick: the system joins neighbouring tables. The AI chat books too, but it cannot pick a
table number; it sends guests who want to choose to the map.

### Guests who ordered by QR code

Guests who sat down without **Seat walk-in** have no time locked. So a table with an open or unpaid QR order is not given to a
booking that starts in the next 2 hours 15 minutes (the longest usual stay plus the cleaning time). Paying, **New PIN** (when
the order is finished) or cancelling the order frees it. An order older than 6 hours no longer counts.

### A number that cannot book online

This rule is off (`RES_NO_SHOW_LIMIT=0`). When it is on, a guest who missed that many bookings in 90 days is told that the **number** cannot book online and to call the
restaurant. Staff see these numbers in the dashboard under **Reservations**, with the missed bookings. **Allow online booking
again** makes the earlier ones stop counting; they stay in the list, and a new one counts again.

## 5. API

| Method and path | What it does |
|---|---|
| `GET /tables?branch_id=` | the tables of a branch |
| `GET /tables/floor/{branch_id}` | every table now: `free`, `reserved`, `occupied`, `inactive`, with the seated booking, the next booking and open orders |
| `GET /tables/options` | `branch`, `party_size` (+ `date`, `time`; empty = right now) → the free tables of the best-fitting size, or joinable groups |
| `PATCH /tables/{table_id}` | `seats`, `label`, `area`, `active` |
| `GET /reservations/availability` | `branch`, `date`, `time`, `party_size` → available, or `alternatives` |
| `GET /site/tables` | public, for the website: `branch`, `date`, `guests` → every start time with a free table |
| `GET /site/table-map` | public: `branch`, `date`, `time`, `guests` → every table with `free`, `taken`, `small` or `bigger` |
| `POST /chat/{sid}/booking` | public, for the ordering app: the same as `/site/bookings`, and the chat knows the booking |
| `POST /site/bookings` | public, for the website: book (the customer rules apply; at most `SITE_BOOKINGS_PER_IP_DAY` per internet address) |
| `POST /reservations` | book (409 with `alternatives` when full); header `Idempotency-Key` makes a retry safe |
| `POST /reservations/walk-in` | seat guests now |
| `GET /reservations?branch_id=&date=&status=` | list by start time |
| `GET /reservations/{no}` | one booking with its history |
| `POST /reservations/{no}/status` | `SEATED`, `COMPLETED`, `NO_SHOW`, `CANCELLED` (+ `reason`) |
| `POST /reservations/expire-no-shows` | mark late bookings now |

`X-Staff-Key` works as for `/orders` when `STAFF_API_KEY` is set.

---------------------------------------------------------------------------------------------------

## 6. Concepts used here

* **Unique keys as locks.** Instead of "check, then write" (which two people can pass at the same time), the write itself is the
  check: an insert that would duplicate an `_id` fails. This is the simplest correct way to prevent double booking in MongoDB.
* **Time as slots.** Overlap between two time ranges becomes "do they share a slot name?", which a database answers instantly.
* **Lazy expiry.** State that changes with time (late → no-show) is brought up to date whenever it is read, so no background
  job has to run. Good for free hosting where apps sleep.
* **Retry on conflict.** If the chosen table is taken between checking and locking, pick again (up to 3 times).
* **Same pattern, same safety as orders:** shared service, two-step confirmation for AI actions, idempotency keys, conditional
  status changes, self-repairing numbers.

---------------------------------------------------------------------------------------------------

## 7. Putting it online

* **Chat app user** (DEPLOY.md 1.1): add `readWrite` on `reservations` and `table_slots` (next to `orders`, `counters`,
  `branch_stock` from Phase 1), so the bot can book. Read access to `tables` is already covered by `read` on the database.
* **Staff app user:** add `readWrite` on `tables`, `reservations` and `table_slots`.
* The tables are created once by whichever part starts first with write rights: **open the staff app (or run the API or
  the ingest) once after deploying, before the first chat booking.** The chat user does not need to create them; until they
  exist, the chat cannot find a free table.
* Booking settings go into the Secrets of the apps that use them (`RES_...`, see `.streamlit/secrets.toml.example`).

---------------------------------------------------------------------------------------------------

## 8. Limits

* Only "neighbouring" tables (consecutive numbers) are joined. If your real tables are arranged differently, renumber them
  or let staff pick tables (`table_nos`) when booking.
* No reminders are sent yet (the old app had WhatsApp reminders); no deposits.
* The opening hours are 24/7 in your data, so any time of day can be booked.
* A seated table is billed with **Bill table** (BILLING.md). Staff logins and reports come in Phase 4.

## 9. Files

```
app/reservations.py           all booking rules: tables, availability, slot locks, statuses, no-shows, floor  <- start here
app/routers/reservations.py   /tables and /reservations API
app/numbering.py              NEW shared numbering (orders and reservations)
app/orders.py                 dine-in orders check the table and link to the seated booking
app/indexes.py                + booking indexes; ensure_service_setup() also creates the tables
app/config.py                 + RES_... settings
chatbot/tools.py              + check_tables, review_booking, confirm_booking, my_bookings, cancel_booking
chatbot/agent.py              + booking rules in the prompt; saves booking numbers with the chat
streamlit_app.py              + "Your bookings" in the sidebar
staff_app.py                  + Floor and Reservations screens
tests/test_reservations.py, tests/test_chatbot_bookings.py   45 new tests
```
