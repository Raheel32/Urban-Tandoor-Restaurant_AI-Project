# Gift cards

**Where:** staff dashboard > Money > Gift cards. **Who:** cashiers, managers and admins (`giftcards.sell`).

**Sell:** start the day, press **Sell a gift card**, type the amount (PKR 500 to 50,000), take the money. Then print the card or
send it on WhatsApp. **The code is shown only once.**

**Use:** Bills > the bill > three dots > **Pay with a gift card** > type the code. If the card has less than the bill, the guest pays the
rest another way. What is left stays on the card. It works at every branch.

| Question | Answer |
|---|---|
| Is a sold card a sale? | Not yet. You owe the guest food. It becomes a sale when it is used, so nothing counts twice |
| Where is the cash? | In today's drawer, as "cash in". Card and online payments are only written down with their number |
| Code lost? | Three dots > **Code lost**. A manager approves. Ask for the names and the day first |
| Wrong amount sold? | **Cancel this card**, only before it is used. A manager approves |
| Bill voided? | The amount goes back on the card |
| Does it expire? | No |

The database keeps only a scrambled form of the code. Nobody, also not staff, can look codes up.

Code: `app/giftcards.py`.
