# Riders: who carries the order, and the cash they collect

```
kitchen: READY ─► a rider is chosen (staff, or the rider taps "Main le jaunga")
              ─► "Nikal gaya": out for delivery, the customer sees the rider's name and a call button
              ─► "Cash mila" / "Card se diya": delivered. The rider now holds the money
              ─► at the counter: staff count it and press "Cash received". It becomes a payment on the bill
```

## Set up a rider (staff app → Orders → 🏍️ Riders → Add a rider)
1. Enter the name, phone number, a PIN (4 to 6 digits, not an easy one like 1234) and the branches.
2. Send the rider the link shown on that screen: your customer app's address with `/#/rider` at the end.
3. The rider logs in with their **phone number or name**, plus the PIN. The login lasts 16 hours.

Two riders cannot have the same name, because a name can be used to log in. To stop a rider's access, open them on the same
screen and switch them off; they are logged out at once. A new PIN also ends old logins. Five wrong PINs pause the login for
15 minutes.

## A delivery
- **Staff** choose the rider on the order's card (Pickup & delivery). They can change it until the order is delivered.
- **Riders** see ready orders of their branches and can take one nobody has yet. If two tap together, the first one gets it.
- Riders see a customer's name and number only for their own orders, and only until they are delivered.
- An online-transfer order cannot leave until staff press "Transfer received".
- Choosing a rider is optional. Without one, deliveries work as before and no rider cash is counted.

## The cash
The rider's screen shows exactly how much to collect: what is left on the bill, with tax and delivery fee. Collected cash is
**not** in the drawer yet, and Day Close says so.

At the counter, on the Riders screen (needs **bills.manage**, with the day started):
1. Check the orders and type the cash you **counted**, then press **Cash received**.
2. **Exact:** done. The bills are paid and the drawer's expected cash goes up.
3. **Missing:** needs a note and a manager (**cash_out.approve**). The bills are paid and the missing amount is recorded as cash
   out, so the drawer still adds up.
4. **Extra:** recorded as cash in.
5. **Card at the door:** press "Slip received" when you get the slip.

If the day is closed while a rider still holds cash, the day remembers it ("With riders" in Past days). The cash goes into the
drawer of the day it is handed in. If the cashier already took the money on the Bills screen, nothing is left to hand in.

## Permissions and settings
| | |
|---|---|
| `riders.manage` | add and change riders (managers and admins by default) |
| `orders.handover` | choose the rider of an order |
| `bills.manage` | receive cash and card slips |
| `CUSTOMER_APP_URL` | the customer app's address, for the riders' link |
| `RIDER_SESSION_HOURS` | how long a rider stays logged in (16) |

## Not included
There is no live map of the rider, and no "could not deliver" button: the rider calls the restaurant.

## Where it is in the code
`app/riders.py` (all the rules), `app/routers/riders.py` (`/rider` API), `web/src/rider/RiderApp.jsx` (phone screen),
`staff_app.py` `rider_picker` and `view_riders`, `tests/test_riders.py`.

## Raast at the door

While an order is on the way, the rider can show a payment QR. **Raast se diya** delivers the order, but staff must check the
bank app and press **Money arrived** under Orders > Riders. See [RAAST.md](RAAST.md).
