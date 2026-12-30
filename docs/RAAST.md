# Payment QR (Raast)

The guest scans a code with any bank app that reads Raast QR codes. The account and the amount are inside the code.

**Set up:** Store settings > Payment QR (permission `raast.manage`, admin only at first). Type the IBAN and the account
title, switch it on, and scan the PKR 10 test code. Never put the IBAN in the code, in GitHub or in a chat. The dashboard
shows only a part of it. Every change is in Activity.

| Where | When |
|---|---|
| Printed bill | While something is still to pay |
| Cashier's screen, payment "Online" | The amount on the screen, tip included |
| Guest's phone (table QR) | After staff made the bill |
| Rider's phone | While the order is on the way |

## Nobody tells the app that the money arrived

This is a person-to-person code made from an IBAN. **Staff must look in the bank app, then press the button.** A screenshot
from the guest is not proof. "Maine pay kar diya" and the rider's "Raast se diya" do not mark a bill as paid: they only ask
staff to check. Automatic confirmation needs a merchant account with a bank or a payment company.

Some bank apps may not fill in the amount. Test with the apps your guests use.

Code: `app/raast.py`.

## Online transfer in the ordering app

A customer who chose online transfer sees the QR on the order screen. For an order that needs a phone call first, it appears after staff
accepted the order. It disappears when staff press **Transfer received**, also on the printed bill, so nobody pays twice.
