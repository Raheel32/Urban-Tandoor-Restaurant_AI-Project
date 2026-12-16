# Marketing consent and the offers list (Phase 9)

**The rule:** a customer only gets offers if **they ticked the box themselves**. The box is never ticked for them.

## Where customers say yes or no

| Where | What they see | Can switch |
|---|---|---|
| App: **Naya account** (sign-up) | ☐ Mujhe offers aur naye deals bhejein (SMS / WhatsApp). Kabhi bhi band kar sakte hain. | on |
| App: **Checkout** (order summary) | the same box, unticked (hidden when they already said yes) | on |
| App: **Mera account** | the same box, showing their choice and since when | on **and** off |
| **Chat** | "stop", "offers band karo", "unsubscribe" → the assistant calls `stop_offers` | **off only** |

- The chat can only switch offers **off**. The assistant cannot sign anyone up. If someone asks for offers in the chat,
  it tells them to tick the box in Account.
- A customer who is not logged in can say "offers band karo, mera number 0300 …". That number is switched off. The
  answer is the same whether the number was on the list or not, so nobody can find out who your customers are.
- **"Forget me"** (deleting the account) deletes the consent too.
- Order updates are not offers. They keep coming whatever the customer chooses.

## What is saved

One document per phone number in the `marketing` collection (for accounts **and** guests who ticked the box at
checkout):

```json
{ "_id": "+923001234567", "name": "Ali Khan", "ok": true, "at": "2026-12-16T13:05:00+05:00", "source": "signup",
  "history": [ {"ok": true, "at": "...", "source": "signup"}, {"ok": false, "at": "...", "source": "chat"} ] }
```

`history` is your **proof of consent**: when and where the customer said yes (the last 20 changes). Every change is also
written to the Activity log (`customer.offers_on` / `customer.offers_off`, with a masked number).

## The staff "Leads" screen

| Who | Sees |
|---|---|
| **Manager, Admin** (`leads.view`) | the list with **masked** numbers (`+92 3** *** 4567`), name, yes/no, since when, how, number of orders, last order, last branch |
| **Manager, Admin** (`leads.export`) | the **Download CSV** button: the list with **full** numbers |
| Cashier, host, waiter, kitchen | not the screen |

Filters: yes / no / all · has ordered at a branch · last order in 30 or 90 days · where they said it · changed after a
date.

**The CSV contains only people who said YES**, even if the screen shows "All". Every download is written to the Activity
log (`leads.exported`: who, when, how many numbers, which filters). In the Activity screen choose **Offers list
downloads** to see them. Names that start with `=`, `+`, `-` or `@` get a `'` in front, so Excel never runs them as a
formula.

An admin can give `leads.view` or `leads.export` to another role on the **Staff** screen.

## How to use the list well

1. Download the CSV just before you send offers. Do not keep old copies: people switch offers off.
2. Send only to these numbers. When someone replies "stop", switch them off (Leads → or ask them to use Account / chat).
3. Keep the file private. It has full phone numbers.

## For the developer

| Piece | File |
|---|---|
| The rules, the list, the CSV | `app/marketing.py` (`set_consent`, `opt_out`, `forget`, `leads`, `export_csv`, `log_export`) |
| Sign-up / checkout / Account | `app/routers/chat.py` (`RegisterIn.marketing`, `PlaceIn.marketing`, `POST /customer/me/marketing`), `chatbot/webchat.py` (`checkout_place`, `account_view`) |
| Chat | `chatbot/tools.py` (`stop_offers`), `chatbot/agent.py` (the OFFERS rule) |
| Staff | `staff_app.py` (`view_leads`), `app/staff.py` (`leads.view`, `leads.export`) |
| App | `web/src/screens/Login.jsx`, `Checkout.jsx`, `Account.jsx` |
| Tests | `tests/test_marketing.py`, eval `stop-offers` |
