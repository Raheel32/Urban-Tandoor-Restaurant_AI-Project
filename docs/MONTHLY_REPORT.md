# Monthly report for the owner

**In the dashboard:** Reports > Monthly report. Only admins see it (`owner.report`). It needs no set-up.

**By email:** GitHub sends the same page on the **1st of every month at about 9:23 in the morning** (it can be some minutes late).
Render cannot do this: its free plan blocks email.

## Set up the email (once, about 10 minutes)

**1. Make an app password in Gmail.** Best with a Gmail account only for the restaurant.
1. Open <https://myaccount.google.com/security> and switch on **2-Step Verification**.
2. Open <https://myaccount.google.com/apppasswords>, type the name `Urban Tandoor`, press **Create**.
3. Google shows 16 letters. Copy them. This is not your normal password, and you can delete it there at any time.

**2. Give GitHub three secrets.** GitHub > your repository > **Settings > Secrets and variables > Actions > New repository secret**.

| Name | What to paste |
|---|---|
| `REPORT_GMAIL_USER` | the Gmail address that sends |
| `REPORT_GMAIL_APP_PASSWORD` | the 16 letters |
| `REPORT_TO` | the owner's email address (more than one: with a comma between) |

`BACKUP_MONGODB_URI` is there already from the backup (docs/BACKUP.md). It can only read.
**Never** put these in the code, in an issue or in a chat.

**3. Test it.** GitHub > **Actions > Monthly report > Run workflow**. Type a month such as `2026-12`, or leave it empty for last month.
Look in the inbox, and in Spam the first time.

## Problems

| The job says | What to do |
|---|---|
| not set up yet | A secret is missing or its name is wrong |
| Could not read the database | See docs/BACKUP.md: it uses the same secret |
| Could not send the email: SMTPAuthenticationError | Make a new app password and replace the secret |

* The project is public, so these logs are public. That is why the job never prints a number, a name or an address.
* GitHub stops timed jobs in a public project after 60 days without a change. It sends you an email first; press **Enable workflow**.

Code: `app/ownerreport.py`, `.github/workflows/monthly-report.yml`.
