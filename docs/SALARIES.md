# Salaries

**Where:** staff dashboard > Admin > Salaries. **Who:** only admins at first (`payroll.manage`). Amounts are private: they are not in the activity log.

1. **Set the pay** once for each person: every month, or by the hour.
2. During the month: **Advance, bonus** adds an advance, a bonus or a deduction. A deduction needs a reason.
3. After the month: **Pay the salary**, check the sum, **Write down as paid**, then **Print the slip**.

| Kind | The sum |
|---|---|
| Every month | The salary. For absent days the app **suggests** 1/30 of the salary a day. The manager decides |
| By the hour | Hours from check-in and check-out x the pay for an hour |

* The app does not send money. Give the cash or make the bank transfer yourself.
* A paid month does not change any more, also when the pay changes later. A mistake: **Cancel this payment**, then pay again.
* A day without check-out has no hours. Correct it in Attendance first.
* Leave days are not taken off. The app knows no labour law: ask an accountant about EOBI, SESSI and income tax.

Code: `app/payroll.py`.
