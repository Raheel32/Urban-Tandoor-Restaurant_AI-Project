# "Goes well with" (Phase 10)

After a customer adds something, the app suggests **one drink**, then **one dessert** ("Saath mein kuch peene ko?").
Before Phase 10 this was always the branch's **best seller**. Now it is the drink or dessert that **people order together
with what is already in the cart**, learned from your real orders:

> Chicken Biryani ke saath log aksar Mango Shake lete hain. Aap bhi?

If there is no clear pair yet, the best seller is suggested as before.

## The rules that did not change

- At most **one drink and one dessert** suggestion per chat ("Nahi shukriya" is respected).
- The dish must be **orderable right now at that branch** (in stock, switched on).
- It must cost at least `UPSELL_MIN_PKR` (200), so never water or tea.
- No AI call: it is plain counting, so it is free, instant and the same every time.

## How the pairs are counted

```
every order at this branch in the last 90 days (cancelled and rejected orders do not count)
   └─ the dishes in that order, each counted ONCE (2 × biryani = "biryani"); the dishes inside a deal count too
        └─ every pair of dishes in the order: +1 "ordered together"
```

For a cart with Chicken Biryani, each candidate drink gets a **share**:

```
share = orders with Biryani AND Mango Shake / orders with Biryani
      = 10 / 10 = 100 %
```

A pair is only used when it was ordered together **at least 3 times** and the share is **at least 15 %**, so one odd
order never decides. The drink with the highest share wins; on a tie, the best seller.

**Not enough data yet?** A branch needs at least **30 orders** in the 90 days. Below that, the app suggests best sellers,
exactly like before. A new branch therefore starts with best sellers and switches to pairings by itself.

## When it is counted

The counts are saved per branch in the `pairings` collection and counted again when they are **older than 24 hours**,
in practice once a day, on the first suggestion of the day. Nothing needs to be scheduled. A manager can also press
**Count again now** on the Pairings screen.

## The staff "Pairings" screen

Under **Pairings** (anyone with `reports.view`: managers and admins by default):

| Dish | Goes with | Orders together | % of dish orders | % the other way |
|---|---|---|---|---|
| Zinger Burger | Mint Margarita | 22 | 100 | 100 |
| Chicken Biryani | Mango Shake | 10 | 100 | 100 |

Read a row as: *of all orders with the Dish, this % also had the Goes-with dish*. This is also a good place to find
ideas for **deals**: two dishes with a high % are natural partners for a combo.

The table shows all pairs, food with food too (naan with karahi). The automatic suggestion only uses drinks and desserts,
as before. There is a **Download CSV** button.

## Settings (`.env`)

| Setting | Default | Meaning |
|---|---|---|
| `PAIRINGS_ENABLED` | `true` | `false` = always the best seller (the old behaviour) |
| `PAIRINGS_DAYS` | `90` | how many days of orders are counted |
| `PAIRINGS_MIN_ORDERS` | `30` | fewer orders at a branch in that time = best sellers instead |
| `PAIRINGS_MIN_TOGETHER` | `3` | a pair needs at least this many orders together |
| `PAIRINGS_MIN_SHARE` | `0.15` | ... and at least this share (15 %) of the orders with the cart dish |
| `PAIRINGS_REFRESH_HOURS` | `24` | count again after this many hours |

## For the developer

| Piece | File |
|---|---|
| Counting, saving, partners, the report | `app/pairings.py` (`count`, `get`, `partners`, `report`) |
| The suggestion | `chatbot/suggest.py` (`upsell` → `goes_with`); the reply carries `reason: "goes_with"` or `"best_seller"` and `goes_with` (the cart dish) |
| Staff screen | `staff_app.py` (`view_pairings`) |
| Tests | `tests/test_pairings.py` |

The app needs no change: it already shows the suggestion's `text`.
