# Attendance

**Staff:** Home > **Check in**, and **Check out** at the end. Everybody only for themselves, with their own login. The time
is the server's, so a wrong clock on a tablet changes nothing.

**Manager:** Admin > **Attendance** (permission `attendance.manage`: manager and admin at first).

| What | How |
|---|---|
| Who works now, who is absent | Day |
| Somebody forgot to check in or out | Correct, type the times |
| Mark late, absent or on leave | Correct, choose the status |
| Hours of the month | Month, then Download for Excel |

- A shift counts for the day it **started**: 18:00 to 02:00 counts for the first day.
- No check-out for more than 16 hours is shown as "No check-out". These hours are not counted until a manager types the time.
- Every correction is in Activity: who, the old times and the new times. Days older than 62 days cannot be changed.
- It is a record of hours. It does not work out salaries.

Code: `app/attendance.py`.
