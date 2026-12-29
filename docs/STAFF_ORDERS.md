# Orders that staff take themselves

For guests who stand at the counter, call by phone, or sit at a table without ordering on their own phone.
Dashboard: **Orders > New order** (or **Add an order** on a table in **Floor**). Permission: `orders.create`
(cashier, waiter, manager, admin at first).

| Kind | What you must type |
|---|---|
| Takeaway | Nothing. A name is optional |
| Table | The table |
| Phone pickup | Phone number and name |
| Delivery | Phone number, name, address, area |

- Type the phone number first: a guest who ordered before is filled in by itself.
- **Send to kitchen** sends the order straight to Cooking. If the day is not started, it waits under New.
- **Send and take payment** also makes the bill and opens it.
- Pressing twice does not make two orders. The server adds up the prices again and checks the stock.

## The guest cancels

Open the three dots on the ticket, then **Cancel this order**.

| When | Who | Ingredients |
|---|---|---|
| Before cooking started | `orders.cancel`; or `orders.create` for an order staff made | Back to stock |
| Cooking had started | The same | Wastage |
| Ready, or with the rider | `orders.cancel` | Wastage |
| The order is on a bill | Void the bill first (approval), then cancel | As above |

The kitchen's screen gets a "Stop cooking" alert.
