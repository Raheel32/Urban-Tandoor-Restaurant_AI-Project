# Ordering at the table: QR code + table PIN

Guests scan the QR code on their table, see the menu and order from their own phone. A 4-digit **table PIN** from the waiter
proves that they really sit there, so nobody can send an order to "Table 5" from home.

## Set it up (once)

1. Staff dashboard → **Front of house → Floor → QR cards**.
2. Click **Print cards**. There are six cards on an A4 page. Cut them out and put each card on its table.
3. Do the same for the other branch (choose it at the top first).

The code of a table never changes. The link starts with `CUSTOMER_APP_URL` (`.env` / Render): if the ordering app moves to
another address, change that and print the cards again.

## Every day

| Step | Who | What |
|---|---|---|
| 1 | Waiter | Seats the guests (**Seat a guest** shows the PIN) or reads the PIN on the table's card on the Floor screen, and tells it to them |
| 2 | Guest | Scans the code, chooses dishes, types the PIN once and sends the order |
| 3 | Staff | Accept the order as always (**Orders → Order board**) |
| 4 | Guest | Can order more, call the waiter, or ask for the bill. Every phone at the table sees the same list and total |
| 5 | Staff | **Bills → Bill this table**: all orders of the table on one bill |
| 6 | System | The bill is paid: the table gets a **new PIN**. The old phones can't order any more |

- Friends may pay with separate bills: the PIN changes after the last one has paid.
- **Clear table** and **New PIN** also change the PIN. Use **New PIN** when guests leave without paying a bill.
- A phone that can't scan: Checkout → Dine-in → type the table number and the PIN. The AI chat asks for the PIN too.
- Orders that staff enter themselves need no PIN.
- After 20 wrong PINs in an hour a table accepts no PIN until staff press **New PIN** (or an hour has passed).
- With `ORDER_AUTO_ACCEPT=true` table orders are accepted automatically too. Leave it `false` to approve each one.

## Where it is in the code

- `app/table_access.py`: the codes, the PINs, the "visit" that keeps the orders of one party together, and the requests.
- `app/orders.py` `prepare_order`: the check itself, for the app, the AI chat and WhatsApp.
- `app/bills.py` `record_payment`: the new PIN after payment.
- `web/src/screens/Table.jsx`: the guest's page. `staff/src/screens/floor.tsx`: PINs, requests and the cards to print.
- Data: `table_access` (one per table), `table_requests` (open requests), `orders.table_visit`.
- Tests: `tests/test_qr_tables.py`.
