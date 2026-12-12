# Abuse protection for the public customer chat

The customer chat is open to anyone on the internet. Without limits, one person or a small script could:
* send thousands of messages and run up your **Gemini bill** (or use up the free quota so real customers get "busy");
* flood the kitchen with **fake delivery orders** using made-up phone numbers;
* block your tables with **fake bookings**.

There are three layers of protection. All of them are on by default, with the limits you chose, and every one can be
changed in `.env` (or the Streamlit Secrets of the customer app).

```
 a customer message ──► 1. message limits ──► the AI ──► review_order ──► 2. order caps ──► place_order ──► 3. 📞 flag
                         per chat link          (asks       (checked here first,          (checked again)   first-time / big /
                         per internet address    Gemini)      so the customer hears                          suspicious orders
                         whole site per day                   it before saying yes)                          wait for a phone call
```

---------------------------------------------------------------------------------------------------

## 1. The ideas, explained simply

### 1.1 Message limits
| Counter | Default | Why |
|---|---|---|
| per chat (the `?sid=` link of one conversation) | **30 an hour, 100 a day** | plenty for asking and ordering; stops scripts |
| per internet address | 120 an hour, 400 a day | someone pressing **New chat** again and again still hits this; higher because a family or an office shares one address |
| the whole site | off (`0`) | a hard ceiling for the AI bill if you want one: after it, everyone is asked to call |

When a limit is reached the customer sees a friendly message, for example
*"You've sent a lot of messages in the last hour. Please try again in about 23 minutes, or call the restaurant."*,
and the AI is **not** asked (so it costs nothing).

**How the counting works:** one small document per counter per hour (and per day) in the `chat_limits` collection. It is
increased with **one atomic update** that only matches while the count is below the limit, so even two messages sent at
the same moment cannot both get past it. If any counter is full, the others are given back (all-or-nothing). MongoDB
deletes old counters by itself after two days (a TTL index).

**Privacy:** internet addresses are never stored, only a fingerprint (a SHA-256 hash). Private addresses (`10.x`,
`192.168.x`, your own PC) are not limited at all: if your host puts a proxy in front of the app, every visitor would
share the proxy's address and one limit would block everybody.

**If the counter itself fails** (for example the Atlas user has no right to write `chat_limits`), the chat keeps working
without limits rather than stopping customers. The error goes to the log.

### 1.2 Order and booking caps (chat only; staff are never limited)
| Rule | Default | What the customer hears |
|---|---|---|
| orders still in progress for one phone number | **2** | *"This number already has 2 orders in progress (ORD-…, ORD-…). Please wait until they are ready, or call the restaurant."* |
| orders one chat may place per day | **3** | *"This chat has already placed 3 orders today. Please call the restaurant for more."* (a new phone number does not help) |
| upcoming bookings for one phone number | **2** | *"This number already has 2 upcoming bookings. Please call the restaurant to book more."* |

The order caps are checked at the **review** step, so the AI tells the customer before they say "yes", and again when the
order is placed (in case two chats try at once). Orders made by staff count as "in progress" too, but staff can always
place orders and bookings.

### 1.3 📞 Call to confirm (no text-message codes)
Sending SMS or WhatsApp codes costs money per message. Instead, a chat order gets a 📞 flag when:
* the number has **never had a completed order** (a first-time customer);
* the number had an order **rejected or cancelled in the last 30 days**;
* the order is **PKR 5,000 or more** (`ORDER_CALL_ABOVE_PKR`);
* the number **already ordered twice today**.

What happens:
* the customer is told at the review step: *"After the order is placed, the restaurant will call this number to confirm
  it before cooking."*;
* on the staff app's **New orders** screen the order shows **📞 Call to confirm before accepting: first order from this
  number.** and the **Accept** button stays grey until someone ticks **I called the customer and they confirmed**;
* who called is saved on the order and in the activity log (*"PENDING -> CONFIRMED (customer called to confirm)"*);
* a fake order is simply **rejected** (no call needed);
* a 📞 order is never accepted automatically, even with `ORDER_AUTO_ACCEPT=true`. Known customers are not flagged, so for
  them nothing changes.

Through the API, accept a 📞 order with `{"status": "CONFIRMED", "phone_confirmed": true}`; without it the answer is
409 *"Call the customer first …"*.

### 1.4 The owner can see it
Every limit that is hit is written to the **Activity** log: *Chat message limit reached* (once per counter, not for
every refused message), *Chat order refused (limit)* and *Chat booking refused (limit)*.

---------------------------------------------------------------------------------------------------

## 2. Settings

```ini
# ---- Abuse protection for the public customer chat (see docs/PROTECTION.md) ----
CHAT_LIMIT_PER_HOUR=30          # messages per chat; 0 = no limit
CHAT_LIMIT_PER_DAY=100
CHAT_IP_LIMIT_PER_HOUR=120      # per internet address
CHAT_IP_LIMIT_PER_DAY=400
CHAT_GLOBAL_LIMIT_PER_DAY=0     # the whole site (0 = off)
ORDER_MAX_OPEN_PER_PHONE=2      # chat orders still in progress per phone
CHAT_MAX_ORDERS_PER_CHAT=3      # orders one chat may place per day
RES_MAX_ACTIVE_PER_PHONE=2      # upcoming chat bookings per phone
ORDER_CALL_TO_CONFIRM=true      # the 📞 flag
ORDER_CALL_ABOVE_PKR=5000       # chat orders this big always get a call
```
The older per-browser settings `MAX_USER_MESSAGES_PER_SESSION` and `MIN_SECONDS_BETWEEN_MESSAGES` still work as an extra
quick check (a page reload resets them, which is why the counters above exist).

---------------------------------------------------------------------------------------------------

## 3. Step by step

### Step 1: update and test
```powershell
cd "D:\urban tandoor\urban_tandoor_mongo"
git checkout main
git pull
.\.venv\Scripts\Activate.ps1
pytest -q
```
Stop both apps (Ctrl+C) and start them again so they load the new code.

### Step 2: see the 📞 flag
1. In the customer chat, order something for pickup with a phone number that has never ordered, and confirm.
2. In the staff app open **New orders**: the order shows **Call to confirm**, and **Accept** is grey.
3. Tick **I called the customer and they confirmed**, then **Accept**.
4. Order again with the same number after that order is completed: no 📞 this time.

### Step 3: see a limit (optional)
Set `CHAT_LIMIT_PER_HOUR=3` in `.env`, restart the customer app and send four messages: the fourth gets the friendly
"try again in about … minutes" message. Open **Activity** in the staff app: *Chat message limit reached*. Set it back to 30.

### Step 4: on Streamlit Cloud
* **Customer app's Atlas user:** add `readWrite` on `chat_limits` (the message counters). Without it the chat still works
  but without message limits.
* **Customer app's Secrets:** nothing is needed for the defaults. To change a limit add, for example,
  `CHAT_LIMIT_PER_HOUR = "30"`.

---------------------------------------------------------------------------------------------------

## 4. What changed in the code

```
app/abuse.py              NEW  message counters, order/booking caps, the call-to-confirm reasons
app/orders.py             caps for chat orders; the 📞 flag; accepting a 📞 order needs phone_confirmed
app/reservations.py       cap on upcoming chat bookings per phone
chatbot/tools.py          review_order checks the caps first and tells the customer about the call
streamlit_app.py          message limits before the AI is asked
staff_app.py              📞 warning and the "I called the customer" tick on New orders
app/routers/orders.py     POST /orders/{no}/status accepts "phone_confirmed"
app/config.py, activity.py, indexes.py    settings, log texts, the TTL index and a phone index
tests/test_protection.py  NEW  14 tests
```
