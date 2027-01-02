# Loyalty points

Customers earn points on every completed order and use them as money off a later one. **1 point = Rs 1.**

```
order completed ──► 1 point per Rs 10 of food ──► balance ──► "Mere points use karein" at checkout (app, WhatsApp)
                    every 10th order: +200 bonus              or staff use them on the bill (dine-in, pickup)
```

The **stamp card** in the app draws the way to the 10th-order bonus, and staff can scan it: [STAMP_CARD.md](STAMP_CARD.md).

## The rules
| Rule | Start value | Example |
|---|---|---|
| Earning | 1 point per Rs 10 of food | Rs 840 of food = 84 points |
| Bonus | 200 points on every 10th order | only orders of Rs 500 or more are counted |
| Using, from | 100 points | |
| Using, at most | 50% of the food on an order | Rs 840 of food = up to 420 points |
| Expiry | points do not expire | |

- Points are given when the order is **completed**, on the food that is really paid for. The delivery charge, tax, tips, a
  discount and the part paid with points earn nothing.
- If staff later add a discount or void the bill, the points of that order are corrected by themselves.
- A cancelled or rejected order gives the points used on it back.
- Points earned at one branch can be used at the other.

## Who earns
Only a customer we can recognise by number: someone **logged in to the app**, or someone who orders **on WhatsApp**. A guest
earns nothing. (A guest who makes a PIN with their first order earns on that order too.)

The app does not check that a new account really owns its number. So if a number already has points from WhatsApp and an app
account is made with it later, those points are **locked** until that number sends us a WhatsApp message.

## What the customer sees
- **App, checkout:** a box "Mere points use karein" on the summary. Ticking it shows the new total before anything is sent.
- **App, Mera account:** the balance, the way to the next bonus, the rules and the last changes.
- **WhatsApp:** a button such as `Points: Rs 200 off` under the order summary. The summary comes again with the new total.
- **Chat:** "mere kitne points hain?" and "points use karo" work too.

## What staff do
- **Bills → 🎁 Points:** if the guest ordered at the table without the app, type their number and press **Add customer**: the
  bill earns points. Then **Use points** takes money off. Both only before the first payment, and the points this same bill has just given can be used next time. Ask to see the points in the
  customer's app first, so nobody else's points are used.
- **Customers → 🎁 Loyalty** (permission **loyalty.view**, managers and admins): points given, used and not used yet, the
  members, one customer's history, and the on/off switch (needs **store.manage**). Off: nobody earns or uses points, and the
  balances are kept.
- **Day Close and Reports → Sales** show the points used, separately from discounts.

"Points not used yet" is money you have promised: 5,000 points means customers can still take Rs 5,000 off.

## Settings (`.env`, all optional)
| Setting | Start | Meaning |
|---|---|---|
| `LOYALTY_ENABLED` | `true` | on or off until the switch on the Loyalty screen is used |
| `LOYALTY_PKR_PER_POINT` | `10` | rupees of food for 1 point (10 = 10% back, 20 = 5% back) |
| `LOYALTY_BONUS_EVERY` | `10` | a bonus on every 10th order (`0` = no bonus) |
| `LOYALTY_BONUS_POINTS` | `200` | how big the bonus is |
| `LOYALTY_BONUS_MIN_ORDER_PKR` | `500` | smaller orders are not counted towards the bonus |
| `LOYALTY_MIN_POINTS` | `100` | points can be used from this balance |
| `LOYALTY_MAX_PERCENT` | `50` | points pay at most this much of the food (never more than 90) |

Set them in the API **and** the staff app, so both follow the same rules.

## Where it is in the code
`app/loyalty.py` (all the rules), `app/orders.py` (using points when an order is placed), `app/bills.py` (points on a bill),
`chatbot/webchat.py` `use_points`, `chatbot/whatsapp_bot.py` `points`, `web/src/screens/Checkout.jsx` and `Account.jsx`,
`staff_app.py` `view_loyalty` and `bill_points_box`, `tests/test_loyalty.py`.
API: `POST /chat/{sid}/checkout/points`, `POST` and `DELETE /bills/{no}/points`.

## Asked before every order

A customer who can use points on an order is always asked before it is placed: in the chat and on WhatsApp by the AI (the code adds the
question if the AI forgets it, `agent.py` `_rewards_question`), with the buttons "Points: Rs 300 off" and "Aise hi place karo"; in the
checkout by a box above "Haan, place karo". When a promo code is valid today the AI also asks "do you have a promo code?", without
naming one.
