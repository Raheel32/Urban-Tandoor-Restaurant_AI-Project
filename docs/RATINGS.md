# Ratings: "Khana kaisa laga?"

After an order is completed, the customer is asked to rate it. Staff see the averages, and an unhappy customer becomes a
complaint by itself, so somebody can answer.

```
order completed ──30 min──► app: a card in the chat    ──► food ⭐, service ⭐, (each dish ⭐, a comment)
                            WhatsApp: a list to tap              │
                                                                 ├─ 3-5 stars ► saved, thank you
                                                                 └─ any 1-2 stars ► saved + a complaint for staff
```

## What the customer does
- **App:** 30 minutes after the order is completed, a card appears in the chat and on the welcome screen. Food and service
  need stars; rating each dish and writing a comment are optional. The same form is on the order's own page straight away.
  "Baad mein" hides the card for that order.
- **WhatsApp:** a list with five rows of stars, first for the food, then the service. Then either "rate each dish?" or, after
  1-2 stars, "what went wrong?". Every tap is saved at once. Typing `4` or `4 stars` works too.
- An order can be rated for 7 days. There is one rating per order.

WhatsApp asks each order **once**, and only when:
- the order was placed on WhatsApp and finished between 30 minutes and 6 hours ago;
- the customer wrote within the last 24 hours (Meta's rule), but not in the last 5 minutes (we don't interrupt).

The API sends the question, so the API must be awake (on Render's free plan, a free monitor such as
UptimeRobot that opens `/health` every 5 minutes keeps it awake). An open staff app sends it too when it has the WhatsApp settings.

## What staff see (Customers → ⭐ Ratings)
- Average food and service stars, the number of ratings, and how many had 1-2 stars, per branch.
- The average per dish, lowest first, and the newest ratings with their comments and complaint numbers.
- The switch **Show dish stars to customers** (needs **store.manage**).

The screen needs the **ratings.view** permission (managers and admins by default).

## Low ratings
If any star given (food, service or a dish) is 1 or 2, a complaint is opened, with the stars and the comment as its text. You
answer it on the Complaints screen as usual. If the customer adds a comment later, the same complaint is updated. If they had
already reported a problem with that order, the stars are added to that complaint as a note.

## What other customers see
A dish's average (`★ 4.6 (12)`) on the website and in the app's menu, once it has 5 ratings, counting the last 180 days.
Comments and names are never shown.

## Settings (`.env`, all optional)
| Setting | Start | Meaning |
|---|---|---|
| `RATINGS_ENABLED` | `true` | switch the whole thing off |
| `RATING_ASK_MINUTES` | `30` | ask this long after the order is completed |
| `RATING_ASK_HOURS` | `6` | WhatsApp: don't ask any more after this |
| `RATING_DAYS` | `7` | how long an order can be rated |
| `RATING_LOW_STARS` | `2` | this many stars or fewer opens a complaint |
| `RATING_PUBLIC_MIN` | `5` | ratings a dish needs before customers see its stars |

## Where it is in the code
`app/ratings.py` (all the rules), `app/whatsapp.py` `ask_ratings` and `chatbot/whatsapp_bot.py` (WhatsApp),
`web/src/components/Rating.jsx` (app), `staff_app.py` `view_ratings`, `tests/test_ratings.py`.
API: `POST /chat/{sid}/orders/{no}/rating`, `GET /chat/{sid}/rating-question`.
