# Stamp card, refer a friend, the wheel

All three use the loyalty points of [LOYALTY.md](LOYALTY.md). There is one balance and one counter.

## Stamp card
**One stamp = one completed order of Rs 500 or more.** A full card (10 stamps) is the 200-point bonus that already existed; the
card only makes it visible. Customers who already have orders start with their stamps filled in.

| The guest | What happens |
|---|---|
| orders in the app while logged in | the stamp comes by itself when the order is completed |
| orders at the counter or through the waiter | opens **Stamp card** in the app; staff press **Bills → Scan stamp card** |

The scanner uses the camera of the tablet or laptop. Without a camera: type the code under the picture, or use a USB scanner.
The code on the phone changes every few minutes, so a photo of somebody's card is soon worth nothing.

Another reward: `LOYALTY_BONUS_EVERY` (stamps per card) and `LOYALTY_BONUS_POINTS`. Changing the number of stamps also moves the
cards people have already started, so decide it before you print the stand.

**A voided bill** takes the stamp back, with the bonus if that stamp had filled the card. Billing the order again gives it again. An
order that was free (100% discount) gives no stamp.

## Refer a friend
The member sends their link. The friend makes an account through it. After the friend's **first completed order of Rs 500 or
more**, both get one extra stamp. It does not count for your own number, for a number that has eaten here before, for a friend who deletes
the account and joins again, or for more than
`REFERRAL_MAX_PER_MONTH` friends in 30 days. Switch: **Customers → Loyalty**.

## The wheel (off)
One spin per completed order of Rs 500 or more, for 7 days. Every spin wins points; the server picks them. With the start values
a spin costs Rs 24.50 on average (`SPIN_PRIZES`, points:how often). An order whose bill was voided has no spin; points already
won with it stay.

**It is switched off on purpose.** Pakistan's Penal Code has rules about lotteries and about prizes offered with a sale (sections
294-A and 294-B). Whether they still apply to a wheel like this is disputed, and some customers may see it as gambling. Ask a
lawyer before switching it on in **Customers → Loyalty**.

## Where it is in the code
`app/rewards.py` (all the rules), `app/loyalty.py` (`stamps`, `add_stamp`, `add_points`), `app/routers/club.py`,
`web/src/screens/Card.jsx`, `web/src/components/StampCard.jsx` and `Wheel.jsx`, `staff/src/screens/scan.tsx`, `tests/test_club.py`.
Data: `member_codes` (deleted by MongoDB), `referrals`, `spins`, `past_members` (one year), `loyalty.extra`, `orders.stamp`, `customers.ref_code`.

## Where the customer finds it

Everything is in **Mera account > Mere inaam**: stamp card with its QR code, the wheel (when it is on), points and the friend link.
Home stays for ordering; the QR stand's page has one line to the account. Old links to `#/card` open the account.
