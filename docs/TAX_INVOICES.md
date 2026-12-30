# Tax invoices (not live)

**Where:** staff dashboard > Money > Tax invoices. **Who:** only admins (`tax.manage`). It starts **Off**.

| Mode | What happens |
|---|---|
| Off | Nothing |
| Practice | Shows for the last paid bills what the Sindh Revenue Board (SRB) would get. Nothing is sent |
| Test with SRB | A person can send one bill marked `Test`. It is not a real invoice |

There is no live mode, on purpose. No tax number and no tax QR code is printed on bills.

## Ask the owner and the accountant

1. Is the restaurant registered with SRB? What are the POS ID, the registered name and the NTN?
2. Which rates count for cash and for card, bank or wallet?
3. Are the menu prices **with** tax, or is tax added on top?
4. SRB's guide works out the tax **before** the discount. Our bills work it out **after**. What is right for us?
5. Is the delivery charge taxed? Who reports Foodpanda orders?

## Test with SRB

`SRB_POS_USER` and `SRB_POS_PASS` go only into Render > Environment. Never into the dashboard, GitHub or a chat.

Sources: [SRB cloud integration guide, July 2026](https://www.srb.gos.pk/srb/wp-content/uploads/2026/07/SRB-POS-API-Cloud-Based-Integration-Guide.pdf),
[SRB POS API document V1](https://www.srb.gos.pk/srb/wp-content/uploads/2026/01/New-POS-API-Document-V1.pdf).
Not tried with SRB's real server yet: that needs the restaurant's login.

Code: `app/taxinvoice.py`.
