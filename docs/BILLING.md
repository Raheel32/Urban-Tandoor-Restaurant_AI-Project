# Bills, payments and Day Close (Phase 3)

Staff can now turn orders into **bills**, add an approved **discount**, take **cash, card or online** payments with **tips**,
**split** a bill between several people, **void** a bill (with refunds), print a **receipt**, and run the cash drawer from
**Start Day** to a **blind-count Close Day**.

```
 orders / seated table ──► BILL (UNPAID) ──payment──► PARTIALLY_PAID ──payment──► PAID ──► order shows "Paid" to the customer
                              │  discount (before paying; reason + approver)
                              └─ void (reason + approver) ──► VOID   (money taken is refunded; the orders can be billed again)

 Start Day (count the opening cash) ──► every payment, refund and cash in/out is stamped with the day ──► Close Day
                                                                               (count first, THEN see what was expected)
```

---------------------------------------------------------------------------------------------------

## 1. Set it up (5 minutes)

No new packages. In PowerShell, in the project folder:

```powershell
.venv\Scripts\activate
git pull
pytest -q                                  # 317 tests should pass
```

New settings for `.env` (also in `.env.example`). The values shown are the defaults:

```ini
# ---- Bills and Day Close ----
TAX_PERCENT=                 # empty = tax not configured (your RULE005). e.g. 16 adds 16% after the discount
TAX_LABEL=Sales tax
MANAGER_CODE=                # only before staff logins exist (STAFF.md): then a typed NAME (+ this code) approves
TIP_PRESETS=5,10,15          # tip buttons (%) on the bill
MAX_DISCOUNT_PERCENT=50      # bigger discounts are refused
CASH_TOLERANCE_PKR=0         # over/short beyond this needs a note at Close Day
DEFAULT_FLOAT_PKR=5000       # suggested opening cash
```

---------------------------------------------------------------------------------------------------

## 2. Try a whole day (staff app)

`streamlit run staff_app.py --server.port 8502`

1. **Day Close** → *Opening cash in the drawer* (e.g. 5000) → **Start Day**. The sidebar now says "Day open since ...".
   (Without it, bills can be made but payments are refused: the cash would have no drawer to count against.)
2. Place an order in the chat (or `POST /orders`).
3. **Bills** → under *Ready to bill* → **Bill** (one order) or **Bill table** (all orders of a seated table, Phase 2).
4. In the bill panel:
   * **Discount** → 10 % → reason *Regular guest* → *Approved by* a manager → **Apply discount**.
   * **Split equally between** 3 → it shows what each person pays (the parts always add up to the rupee).
   * **Payment method** Cash → amount → **Tip** 10 % → *Cash received* 1000 → it shows the **change** → **Take payment**.
     Take one payment per person for a split bill (each can use a different method).
   * **Download receipt** (plain text).
5. **Day Close** → the day's sales by method, tips, discounts, voids → **Cash in / cash out** if money went in or out of the
   drawer (taking money OUT needs an approver).
6. **Close Day** → count the drawer and enter it → **Enter count**. Only now the **expected** amount and the **over / short**
   are shown. Leave a float for the next day → add a note if it is over/short → **Close Day**. The last 10 days are listed below.

**With the API** (http://127.0.0.1:8000/docs):
```powershell
Invoke-RestMethod -Method Post http://127.0.0.1:8000/days/start -ContentType "application/json" -Body '{"branch":"PECHS","opening_float":5000}'
Invoke-RestMethod -Method Post http://127.0.0.1:8000/bills -ContentType "application/json" -Body '{"order_nos":["ORD-2026-000001"]}'
Invoke-RestMethod -Method Post http://127.0.0.1:8000/bills/BILL-2026-000001/payments -ContentType "application/json" `
  -Body '{"method":"cash","tip":50,"received":1000}'
Invoke-RestMethod http://127.0.0.1:8000/bills/BILL-2026-000001/receipt
Invoke-RestMethod -Method Post http://127.0.0.1:8000/days/current/UTG-KHI-001/close -ContentType "application/json" `
  -Body '{"counted_cash":5890}'
```

---------------------------------------------------------------------------------------------------

## 3. How the money is worked out

| On the bill | How |
|---|---|
| Subtotal | the orders' food totals (prices were checked when the orders were placed) |
| − Discount | percent of the subtotal, or an amount (max `MAX_DISCOUNT_PERCENT`) |
| + Tax | only if `TAX_PERCENT` is set: on the subtotal after the discount. The rate is saved on the bill, so changing the setting later never changes old bills |
| + Delivery | the delivery fee of delivery orders (if `DELIVERY_FEE_PKR` was set; otherwise the bill says so) |
| = **Total** | what the bill costs |
| Payments | each: amount towards the bill + optional tip. Cash also records *received* and *change* |
| Balance | total − payments (+ refunds back). The bill is **PAID** at exactly 0 |

**Tips are not sales.** They are recorded with each payment and reported separately.

**Day Close, expected cash:**

```
expected = opening cash + cash payments + cash tips − cash refunds (incl. refunded tips) + cash in − cash out
over/short = counted − expected
to bank   = counted − cash left for the next day
```

---------------------------------------------------------------------------------------------------

## 4. Rules the code enforces

* **An order is billed only once.** Billing claims each order with a conditional update; a second bill for it is refused.
  Voiding a bill releases its orders so they can be billed again. Rejected or cancelled orders cannot be billed.
* **No overpaying, no double payments.** A payment can't be more than the balance (extra goes in the tip). Every change to a
  bill is conditional on its `version`, so if two cashiers press **Take payment** at once, only one is recorded.
* **Discounts** need a reason and an approver (and `MANAGER_CODE` when set), and can only change **before** the first payment.
* **Voids** need a reason and an approver. Money already taken is **refunded** and recorded in the current open day.
* **Payments and refunds need an open day** at the bill's branch; every one is stamped with that day.
* **One open day per branch**, enforced by a lock document (`day_locks`) whose `_id` is the branch, like the table slot locks.
* **Cash out** needs a reason and an approver and cannot be more than the drawer should hold.
* **Blind count:** the screen shows the expected cash only after the count is entered, and then keeps that count fixed
  (refreshing the page starts a new count, so this relies on trust until Phase 4 logs who did what). The API's
  `GET /days/current/{branch}` hides the expected cash for the same reason; Close Day works it out on the server.
* **Close Day is refused while a bill is partly paid**, and **needs a note** when over/short is beyond `CASH_TOLERANCE_PKR`.
  Unpaid bills are listed on the closed day (`unpaid_bills_at_close`).
* **Numbers never repeat:** `BILL-2026-000001`, `DAY-2026-000001` (the same self-repairing numbering as orders and bookings).
* **All money is Decimal**, rounded half-up to 2 decimals (`app/money.py`); amounts are shown as whole rupees where they are whole.

---------------------------------------------------------------------------------------------------

### Start the day first

| Who | Before Start Day | After Start Day |
|---|---|---|
| **Cashier** | one screen: Start Day | all their screens, but **not** Day Close |
| **Manager, admin** | every screen, but orders cannot be accepted | everything, including Day Close |
| **Waiter** | their screens, but orders cannot be accepted | everything as usual |
| **Customer** | can order; the order waits in New orders | as usual |

- Each branch has its own day. When a manager closes the day, the cashier is back to Start Day.
- Cash in, cash out, the drawer count and Close Day are for managers and admins (`day.manage`). Cashiers have `day.start`.
  An admin can give a role `day.manage` again in Staff -> Roles and permissions; that role is then not held up either.
- With `ORDER_AUTO_ACCEPT` on, orders also wait until the day is started.
- `REQUIRE_OPEN_DAY=false` in `.env` lets orders be accepted, and cashiers work, without Start Day.

## 5. API

| Method and path | What it does |
|---|---|
| `POST /bills` | `{"order_nos": [...]}` or `{"reservation_no": "..."}` |
| `GET /bills?branch_id=&status=&business_date=` | list |
| `GET /bills/unbilled/{branch_id}` | orders still to bill |
| `GET /bills/{no}` · `/receipt` · `/split?parts=3` | the bill · plain-text receipt · equal shares of the balance |
| `POST /bills/{no}/discount` | `kind` percent / amount / none, `value`, `reason`, `approved_by`, `manager_code` |
| `POST /bills/{no}/payments` | `method`, `amount` (empty = all), `tip`, `received` (cash), `reference` |
| `POST /bills/{no}/void` | `reason`, `approved_by`, `manager_code` |
| `POST /days/start` | `branch`, `opening_float` |
| `GET /days/current/{branch_id}` | the open day, running totals (no expected cash), cash moves, open bills |
| `POST /days/current/{branch_id}/cash-moves` | `kind` IN / OUT, `amount`, `reason` (+ approval for OUT) |
| `POST /days/current/{branch_id}/close` | `counted_cash`, `float_left`, `note` |
| `GET /days?branch_id=` · `GET /days/{day_no}` | past days with their totals and count |

---------------------------------------------------------------------------------------------------

## 6. Concepts used here

* **Never store a total you can recalculate.** A bill stores its parts (subtotal, discount, tax rate, fee, payments, refunds);
  the total, paid and balance are recalculated every time it is read, so they can never disagree.
* **Decimal, not float, for money.** `0.1 + 0.2` is not `0.3` in floating point; in Decimal it is.
* **Optimistic concurrency.** Each bill has a `version`. An update says "only if the version is still 5", then makes it 6.
  If someone else changed it first, the update matches nothing and the user is asked to refresh.
* **Separation of duties.** The person who discounts or voids is not enough on their own: a named approver (and a code) is
  recorded. Phase 4 turns this into real staff logins and roles.
* **Blind count.** Cashiers count before they know the answer, so a short drawer cannot be "corrected" to match.

---------------------------------------------------------------------------------------------------

## 7. Putting it online

* **Staff app user:** add `readWrite` on `bills`, `day_sessions`, `day_locks`, `cash_moves` (and `orders`, which it already has).
* **Chat app user:** nothing new. Customers only read their orders, which now show "Paid".
* Staff logins (STAFF.md) replace typed approver names: discounts, voids and cash out are approved by a logged-in manager or
  by a manager's username + PIN. Until the first account exists, `MANAGER_CODE` is the only protection.

---------------------------------------------------------------------------------------------------

## 8. Limits

* No card machine or online payment gateway is connected: staff record what was paid (with the slip/transfer reference).
* Split by items is not built; split equally, or take any amounts you like as separate payments.
* A closed day cannot be reopened (on purpose); correct mistakes with a void and a new bill on the next day.
* Tax and the bank promotion (your RULE004) stay off until their rules are confirmed; the bank promotion can be applied as a
  discount with the reason "Bank promotion".
* Staff logins, roles and reports are Phase 4.

## 9. Files

```
app/bills.py              all bill rules: billing orders, discounts, payments, tips, split, void, receipt   <- start here
app/days.py               Start Day, one open day per branch, cash in/out, totals, blind Close Day
app/money.py              Decimal money, exact splits, approvals
app/routers/billing.py    /bills and /days API
app/orders.py             orders show "paid" once their bill is paid
app/indexes.py            + billing indexes
app/config.py             + TAX_PERCENT, MANAGER_CODE, TIP_PRESETS, MAX_DISCOUNT_PERCENT, CASH_TOLERANCE_PKR, DEFAULT_FLOAT_PKR
staff_app.py              + Bills and Day Close screens; day status in the sidebar
streamlit_app.py          "Paid" next to the customer's order
tests/test_billing.py     24 new tests
```

## Extra charges

Make the list once in Store settings > **Extra charges** (permission `charges.manage`): an amount (Birthday set-up PKR 1,500)
or a percent of the food (Service 5%). Nothing is added by itself. On the bill the cashier presses **Add a charge** and picks
from the list, or types a one-time charge. Only before the first payment. A percent follows the discount. No tax is worked
out on a charge. Every charge is in Activity with the name of who added it. Code: `app/charges.py`.

## Take the money and print

**Take PKR ... and print** takes the payment and prints the bill in one step. **Take payment without printing** is below it
(hidden when "Print the bill when it is fully paid" is on).

## Find an old bill

The search at the top finds bills of any day at this branch: the last digits of the number, `BILL-33`, or the name.

## Send the bill on WhatsApp

Three dots on the bill (or the button on a paid bill) > **Send on WhatsApp**. WhatsApp opens with the bill written in the message;
staff press Send. It goes from the WhatsApp of that phone or computer, not from the bot, so it costs nothing. Activity notes that it
was opened, not that it was sent.

## Day close in words

After the count, the screen says how much is missing or too much, shows the whole sum, and lists what to check first. Before the count
it still shows nothing, so nobody can type the expected number.
