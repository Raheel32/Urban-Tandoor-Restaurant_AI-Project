# The customer app API (`/chat`, `/customer`, `/customers`)

This is the "back end" for the customer app (React, in `web/`, see **web/README.md**). The app itself shows screens. Every time a
customer taps something, the app asks this API, and the API answers with what to show.

The API adds **no new business rules**. It is a new door into the same rooms:

| What the app does | Which existing rules decide |
|---|---|
| chat message | the same AI assistant as the Streamlit chat (`chatbot/agent.py`, `chatbot/tools.py`) |
| – / + / Add buttons | the same cart (`chatbot/cart.py`): branch prices, sizes, **live stock** |
| Checkout screen | the same two steps as the chat: `review_order` (nothing sent) → `place_order` (sent) |
| limits | the same message limits, order caps and 📞 call-to-confirm (`app/abuse.py`, docs/PROTECTION.md) |
| order tracking | the same order statuses the staff app changes (`app/orders.py`) |

New: **customer accounts** (`app/customers.py`), the **quick replies and upsell** (`chatbot/suggest.py`) and the
**staff Customers screen**.

---

## 1. Try it on your PC (5 minutes)

```powershell
cd "D:\urban tandoor\urban_tandoor_mongo"
.venv\Scripts\activate
git pull
pip install -r requirements.txt
uvicorn app.main:app --reload
```

Open **http://127.0.0.1:8000/docs**. Scroll to **Customer app: chat**. Each endpoint has a **Try it out** button:

1. `POST /chat/session` → **Try it out** → **Execute**. Copy the `sid` from the answer (about 22 letters).
2. `POST /chat/{sid}/cart/branch` → paste the sid → body `{"branch": "PECHS"}` → Execute.
3. `POST /chat/{sid}/cart/add` → body `{"menu_id": "MENU001", "quantity": 2}`. The answer has the cart (Rs 840) and an
   `upsell` (Mint Margarita) with quick-reply buttons.
4. `POST /chat/{sid}/message` → body `{"text": "Mint margarita bhi add karo"}`. This one uses Gemini.
5. `POST /chat/{sid}/checkout/review` → body `{"order_type": "pickup", "name": "Ali", "phone": "0300 1234567"}`.
   Nothing is sent yet. Copy the `token`.
6. `POST /chat/{sid}/checkout/place` → body `{"token": "<the token>"}` → the order appears in the staff app.

> **What is a sid?** The chat's key, exactly like the `?sid=` link of the Streamlit chat. Anyone who has it can open
> that chat, so the app keeps it only on the customer's own phone. Chats are deleted 24 hours after the last message.

---

## 2. Customer accounts (phone + PIN)

**Why a PIN and not an SMS code?** SMS codes cost money for every login. A PIN the customer chooses is free and uses the
same safe storage as staff PINs.

| Rule | Setting (`.env`) | Default |
|---|---|---|
| PIN length (digits only) | `CUSTOMER_PIN_MIN`, `CUSTOMER_PIN_MAX` | 4 – 6 |
| Wrong PINs before logins pause | `CUSTOMER_MAX_FAILED_LOGINS` | 5 |
| ... for how long | `CUSTOMER_LOCK_MINUTES` | 15 |
| "Remember me on this phone" | `CUSTOMER_REMEMBER_DAYS` | 30 days |
| Without "remember me" | `CUSTOMER_SESSION_HOURS` | 12 hours |
| Saved addresses | `CUSTOMER_MAX_ADDRESSES` | 3 (newest first) |
| Login tries per internet address | `CUSTOMER_LOGIN_TRIES_PER_IP_HOUR` | 30 per hour |
| New accounts per internet address | `CUSTOMER_SIGNUPS_PER_IP_DAY` | 10 per day |

- **Easy PINs are refused**: 1111, 1234, 4321, 2580, 786 ..., and the last digits of the customer's own number.
- **The PIN is never stored.** Only a one-way hash with a random salt is kept (PBKDF2, like staff PINs). Login tokens are
  stored only as a SHA-256 hash too.
- **Orders in an account:** only orders placed **while logged in**. We cannot prove a phone number belongs to the
  person typing it (no SMS). So if somebody signs up with *your* number, they still cannot see what you ordered before.
- **Addresses:** a delivery placed while logged in saves its address automatically (with landmark and rider note).
- **"Create a PIN on your first order":** the Checkout screen can send `new_pin` with the order. The order's name and
  number become the account. If the number already has an account, the order still goes through; the app is simply told.
- **Forget me** deletes the account and its logins. The orders stay, because the restaurant must keep its sales
  records, but they are no longer linked to anyone's account.

### Forgot PIN → the restaurant resets it

1. The customer calls the restaurant.
2. Staff open the staff app → **Customers** (needs the new permission *customers.manage*; admins and managers have it).
3. Search the number. **Call the number on the account back.** That call is what proves the caller owns the number.
4. Tick **"I called this number"** → **New PIN**. A 6-digit PIN appears **once**. Read it out.
5. The customer logs in with it and can change it in the app.

Every reset and deletion is written to the **Activity** log (with the number masked).

---

## 3. Quick replies and the upsell

Plain rules, **no AI call** (free and instant):

- After something is added, the app gets **one** suggestion: a **drink** if the cart has food but no drink, otherwise a
  **dessert**. It must be orderable at that branch right now, cost at least `UPSELL_MIN_PKR` (200, so never water or tea),
  and be the one people order **together** with what is in the cart ("goes well with", [PAIRINGS.md](PAIRINGS.md));
  without enough order history, that branch's best seller of the last 30 days. Before there are sales, the cheapest one.
  The suggestion carries `reason`: `goes_with` or `best_seller`.
- **At most one drink and one dessert suggestion per chat**, so "Nahi shukriya" is respected.
- Quick-reply buttons come with every answer. Each one tells the app what to do when tapped:

| action | what the app does |
|---|---|
| `send` | send `value` as a chat message (e.g. "Haan, place karo" after an order summary) |
| `add` | `POST /chat/{sid}/cart/add` with `value` as the dish: **no AI call** |
| `branch` | `POST /chat/{sid}/cart/branch` |
| `menu` | open the picture menu |
| `checkout` | open the Checkout screen |
| `track` | open the tracking screen for order `value` |
| `dismiss` | just hide the suggestion |

**The AI's own answer buttons.** When the assistant asks a question with fixed answers (which branch, today or tomorrow,
how many guests, 60 / 90 / 120 minutes, yes or no), it adds one hidden line such as `[[choices: PECHS | Gulshan-e-Iqbal]]`.
The API removes that line from the text (it is never saved or shown) and sends the options as `send` buttons, at most 4,
in the customer's language. Buttons for a waiting order or booking summary ("Haan, place karo" / "Haan, book karo") come
from the code and always win. "Table book karni hai" is not offered while a booking is already being discussed.

---

## 4. Every endpoint

All answers are JSON. Errors are `{"detail": "a message you can show the customer as it is"}` with status:
401 not logged in / wrong PIN, 404 not found, 409 conflict (summary expired, number already registered),
422 a rule was broken (e.g. no branch chosen), 423 logins paused, 429 a limit was reached.

### Without a chat
| Request | Answer |
|---|---|
| `GET /chat/settings` | assistant name, greeting, order types, payment choices, delivery fee, PIN length ... |
| `GET /chat/branches` | `[{id, name, address, hours, open, status_text, hours_text, opens_at, closes_at}]` (`open` = taking customer orders now, see [HOURS.md](HOURS.md)) |
| `GET /chat/deals?branch=` | approved deals: `[{deal_id, name, includes, choices, price_pkr, normal_price_pkr, saving_pkr, can_order, note, when}]` (see [DEALS.md](DEALS.md)) |
| `GET /chat/delivery/areas` | `{enabled, free_above_pkr, areas: [{zone_id, area, branch_id, branch_name, fee_pkr, min_order_pkr, free_above_pkr, eta_minutes, active}]}` (see [DELIVERY.md](DELIVERY.md)) |
| `GET /chat/menu?branch=PECHS` | `{branch, sections: [{category, items: [{menu_id, name, price_pkr, can_add, note, image}]}], popular}` |
| `GET /chat/images/{menu_id}` | the dish picture (cached by the browser for a day) |

### The chat (`{sid}` from `POST /chat/session`)
| Request | Body | Notes |
|---|---|---|
| `POST /chat/session` | `{"sid": optional}` | resume or start; returns `messages`, `cart`, `suggestions` |
| `POST /chat/{sid}/message` | `{"text"}` | **the only call that uses Gemini**; counts toward the message limits |
| `POST /chat/{sid}/cart/branch` | `{"branch": "PECHS", "move"?: true}` | `move`: the cart has dishes; add them again at that branch |
| `POST /chat/{sid}/cart/add` | `{"menu_id", "quantity", "variant_id"?, "addon_ids"?, "notes"?}` | returns the upsell |
| `POST /chat/{sid}/cart/deal` | `{"deal_id", "quantity"?, "choices"?}` | a deal as one cart line (its parts in `includes`) ([DEALS.md](DEALS.md)) |
| `POST /chat/{sid}/cart/deal/switch` | `{"deal_id"}` | the dishes in the cart become that cheaper deal (`suggestions.deal_hint`) |
| `POST /chat/{sid}/cart/set` | `{"line_id": "L1", "quantity": 3}` | the – / + buttons; 0 removes the line |
| `DELETE /chat/{sid}/cart` | | empties the cart, keeps the branch |
| `POST /chat/{sid}/reorder` | `{"order_no"}` | "Dobara"; logged in; today's prices and stock apply |
| `POST /chat/{sid}/checkout/review` | `{"order_type", "name"?, "phone"?, "address"?, "address_id"?, "area"?, "landmark"?, "delivery_instructions"?, "pickup_time"?, "payment"?, "note"?, "table_no"?, "use_points"?}` | **nothing is sent**; returns the summary + `token` |
| `POST /chat/{sid}/checkout/points` | `{"use": true}` | logged in: the same summary with loyalty points used (`false`: kept), a new total and a **new `token`** ([LOYALTY.md](LOYALTY.md)) |
| `POST /chat/{sid}/checkout/place` | `{"token", "new_pin"?, "remember"?}` | sends the order; `new_pin` makes an account |
| `GET /chat/{sid}/orders/{order_no}` | | live status + `steps` for the tracking screen; poll every `poll_seconds` (15) |
| `GET /chat/{sid}/orders/{order_no}/receipt` | | the bill as a receipt (see below) |
| `POST /chat/{sid}/orders/{order_no}/cancel` | | only while the order still waits for the restaurant |
| `POST /chat/{sid}/orders/{order_no}/complaint` | `{"kind", "text"}` | report a problem ([COMPLAINTS.md](COMPLAINTS.md)); the order view shows `complaint` |
| `POST /chat/{sid}/staff` | `{"reason"?}` | talk to a real person ([LIVE_CHAT.md](LIVE_CHAT.md)); poll `GET /chat/{sid}/live` |
| `POST /chat/{sid}/voice` | the recording itself (`Content-Type: audio/webm`, `audio/ogg` or `audio/mp4`; header `X-Voice-Seconds`) | **logged in only**; returns `{"text", "urdu"}` to check before sending; nothing is saved ([VOICE.md](VOICE.md)) |
| `DELETE /chat/{sid}` | | deletes the saved chat |

Logged in? Add the header `Authorization: Bearer <token>`. Then name, phone and saved addresses are filled in, the
order is linked to the account, and the AI is told the customer's name and saved addresses (as data, never as
instructions).

**Checkout from the app and checkout in the chat are the same thing.** The summary from `checkout/review` is saved with
the chat for `CHAT_REVIEW_MINUTES` (15). The customer can tap **Place order**, or type "haan" in the chat, and either
way the same `place_order` runs. If the cart changes after the summary, placing is refused until a new summary is shown.

### Accounts
| Request | Body |
|---|---|
| `POST /customer/register` | `{"phone", "name", "pin", "remember"}` → `{token, expires, account}` |
| `POST /customer/login` | `{"phone", "pin", "remember"}` → `{token, expires, account}` |
| `POST /customer/logout` | (with the token) |
| `GET /customer/me` | name, masked phone, addresses, last 10 orders with their dishes ("Dobara") |
| `POST /customer/me/addresses` | `{"address", "label"?, "landmark"?, "instructions"?}` |
| `DELETE /customer/me/addresses/{id}` | |
| `POST /customer/me/pin` | `{"old_pin", "new_pin"}` |
| `POST /customer/me/forget` | `{"pin"}` → the account is deleted |

### Staff (permission `customers.manage`)
| Request | |
|---|---|
| `GET /customers?q=0300` | accounts with their full number |
| `POST /customers/{phone}/reset-pin` | `{"temporary_pin": "583920"}` |
| `DELETE /customers/{phone}` | |

### The bill / receipt

As soon as staff make the bill on the **Bills** screen, the order's tracking answer carries `bill` (`bill_no`,
`status`: UNPAID / PARTIALLY_PAID / PAID, `total_pkr`, `balance_pkr`) and the app shows "🧾 Bill · Unpaid · Rs X due".
`GET .../receipt` gives the whole receipt: dishes, subtotal, discount, tax (only when `TAX_PERCENT` is set), delivery,
total, payments (method, tip, change), balance, and `text` (a plain-text copy used by the app's **Share** button).

* It is the **same bill** the staff see (same code, same amounts), without what is only for staff: who made it or took
  the money, who approved a discount, the discount's reason, card or transfer references.
* Only the customer whose order it is can see it (from the same chat, or logged in to the account that placed it).
  A table bill that also covers **someone else's** order is not shown (403): the restaurant hands that one out.
* A voided bill disappears; the new bill appears when staff make it. The receipt screen refreshes every 15 seconds, so
  "Unpaid" turns into "Paid" by itself.
* **Download PDF** uses the phone's own print → "Save as PDF" (only the receipt is printed). **Share** opens the phone's
  share menu (WhatsApp, email…); on a laptop it copies the receipt or opens WhatsApp Web.

---

## 5. CORS: letting the app's web address call the API

A browser only lets a page on one address (the app on `http://localhost:5173`) call another address (the API on
`http://127.0.0.1:8000`) if the API says so. That permission is **CORS**. The API allows only the addresses in:

```
APP_CORS_ORIGINS=http://localhost:5173,http://127.0.0.1:5173,http://localhost:5174
```

When the app and the website (`site/`) go on Vercel, add both addresses here (e.g.
`https://urban-tandoor-app.vercel.app,https://urban-tandoor.vercel.app`, see site/README.md).

`RESTAURANT_PHONE=021 111 000 000` shows a "Call karein" button on the tracking screen (empty = hidden).

`API_TRUST_PROXY=false` by default. Set it to `true` only when the API runs behind a proxy or host that adds the
`X-Forwarded-For` header. Then the limits per internet address see the visitor's real address.

---

## 6. New collections

| Collection | What | Backed up? |
|---|---|---|
| `customers` | one per account: name, PIN hash, saved addresses | yes (encrypted, like everything) |
| `customer_sessions` | login tokens (hashed); MongoDB deletes them when they expire | no (people just log in again) |

Orders placed while logged in get one extra field, `customer_account` (the phone number).

The API on your PC uses your main database user, so nothing needs to change in Atlas. The Streamlit customer chat does
not use these collections.

## Stamp card and counter stand

| Request | Body | Answer |
|---|---|---|
| `GET /club/hub?code=` | | branch, guest Wi-Fi (only with a stand's code), Instagram, Google review link ([HUB.md](HUB.md)) |
| `POST /club/suggestions` | `{"text", "phone"?, "code"?}` | the suggestion box; 30 per internet address per day |
| `GET /club/card` | | logged in: `loyalty`, `member` (`code`, `seconds`), `referral`, `spin` ([STAMP_CARD.md](STAMP_CARD.md)) |
| `POST /club/spin` | | logged in: `{"points", "order_no"}`; 409 when there is no spin |

`POST /customer/register` and `POST /chat/{sid}/checkout/place` (with `new_pin`) also take `ref`, the code of a friend's link.
