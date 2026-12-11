# Go-live safety: backups and automatic tests (Phase 7)

Two safety nets before the app is used for real:

| | What | Where |
|---|---|---|
| **A** | **Nightly encrypted backup** of the whole database, kept 14 days, plus the same command on your PC | GitHub Actions + `python -m app.backup` |
| **B** | **All tests run by GitHub** on every pull request and every change to `main`: a red cross before you merge something broken | GitHub Actions |

```
 every night 02:17 ──► GitHub (Database backup) ──read-only user──► MongoDB Atlas
                            │  python -m app.backup create   → one encrypted .utbak file
                            │  python -m app.backup verify   → opens it again and checks every collection
                            ▼
                       Artifacts (kept 14 days, downloadable from the Actions page)

 your PC ──► python -m app.backup create        → backups\urban_tandoor-2026-12-12_021700.utbak (newest 14 kept)
             python -m app.backup test-restore  → the real proof: restore into a scratch database, compare, delete it
             python -m app.backup restore       → bring the data back

 every pull request / push to main ──► GitHub (Tests) ──► pytest: ✓ green tick or ✗ red cross on the pull request
```

---------------------------------------------------------------------------------------------------

## 1. The ideas, explained simply

### 1.1 Why we need our own backups
The free Atlas tier (**M0**) makes **no backups at all**. If someone runs the wrong command (`--reset-stock`, a bad
script, a deleted collection), or the cluster is lost, the orders, bills and Day Close history are gone. Paid Atlas
tiers have backups built in; until then, this is the safety net.

### 1.2 A backup you have never restored is only a hope
So there are three levels of checking:
1. Every backup is **opened again straight after it is made**; a file that does not open is never kept.
2. `verify` opens a backup and checks every collection against its **SHA-256 checksum** (a fingerprint: one changed
   letter gives a completely different fingerprint).
3. `test-restore` really **restores** it into a scratch database, compares the number of documents in every collection,
   and deletes the scratch database. Do this once a month (step A6).

### 1.3 Why the file is encrypted
A backup holds customers' phone numbers and addresses and the staff PIN hashes. The nightly copies are stored on GitHub,
and this repository is **public**. So every backup is encrypted with **AES-256-GCM**, using a key made from your
**BACKUP_PASSPHRASE** (with scrypt, which is slow on purpose so that guessing passphrases is slow too).
GCM also **seals** the file: if one byte is changed, or the passphrase is wrong, it refuses to open at all.

> ⚠️ **Lose the passphrase and nobody can open the backups, not even you.** Save it in a password manager (or write
> it down and keep it somewhere safe) before you make the first backup.

### 1.4 What is in a backup
Every collection of the database, one document per line in MongoDB's *Extended JSON*, which keeps the exact types
(ObjectId, dates, Decimal128 money, pictures). Not copied: `staff_sessions` (log-in tokens; people simply log in again)
and `assistant_usage` (today's AI question counters). Indexes are not stored: a restore rebuilds them with the app's
own `app/indexes.py`.

### 1.5 Automatic tests (continuous integration)
The 400+ tests you run with `pytest -q` now also run on GitHub's computers on every pull request. The pull request page
shows **✓ All checks have passed** or **✗ Some checks were not successful** before you press *Merge*. The tests need no
secrets: they use an in-memory database and a scripted AI.

---------------------------------------------------------------------------------------------------

## Part A: backups

### Step A1: choose a passphrase
At least 12 characters; four or five random words is easy to type and hard to guess, for example
`mango-river-lantern-42-quietly`. Save it in your password manager **now**.

### Step A2: a read-only Atlas user for the nightly backup
GitHub only needs to **read** the database, so give it a user that cannot change anything.
1. Atlas → **Security → Database Access → Add New Database User**.
2. Username `backup_reader`, *Autogenerate Secure Password* → **Copy** it.
3. *Database User Privileges* → **Built-in Role → Only read any database**.
4. **Add User**.
5. Network: GitHub's computers have no fixed address. The `0.0.0.0/0` entry you added for Streamlit Cloud
   (DEPLOY.md 1.2) already allows them.
6. Build its connection string like your other one (DEPLOY.md 1.3), with `backup_reader` and its password:
   `mongodb+srv://backup_reader:PASSWORD@cluster0.xxxxx.mongodb.net/?retryWrites=true&w=majority`

### Step A3: give GitHub the two secrets
GitHub → your repository → **Settings → Secrets and variables → Actions → New repository secret**:

| Name | Value |
|---|---|
| `BACKUP_MONGODB_URI` | the `backup_reader` connection string from step A2 |
| `BACKUP_PASSPHRASE` | your passphrase from step A1 |

Secrets are never shown in the logs, and pull requests from other people's copies of the repository cannot read them.
(Only if your database is **not** called `urban_tandoor`: on the **Variables** tab add `MONGODB_DB` with its name.)

### Step A4: run the first backup by hand
GitHub → **Actions → Database backup → Run workflow → Run workflow**. After a minute or two the run turns green.
Open it: under **Artifacts** there is `urban_tandoor-2026-12-12_…`. From now on it runs by itself every night at
02:17 (Pakistan time) and each night's file is kept for 14 days.

If it turns red, open the failed step:
* *Add the repository secrets …*: step A3 is missing or a name is misspelt.
* *ServerSelectionTimeoutError*: the Atlas network list does not allow `0.0.0.0/0`, or the cluster is paused.
* *Authentication failed*: the user name or password inside `BACKUP_MONGODB_URI` is wrong.

### Step A5: backups on your PC too
```powershell
cd "D:\urban tandoor\urban_tandoor_mongo"
git checkout main
git pull
.\.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt          # adds the cryptography package
```
Add the passphrase to your `.env` (never commit `.env`; it is already in `.gitignore`):
```ini
BACKUP_PASSPHRASE=mango-river-lantern-42-quietly
```
Make a backup:
```powershell
python -m app.backup create                   # into .\backups, keeps the newest 14
python -m app.backup create --out "D:\UrbanTandoorBackups" --keep 30     # another folder, keep 30
python -m app.backup list
```
Better still, keep the folder outside the project (or copy the files to Google Drive / a USB stick now and then),
so one broken disk does not take both the app and its backups.

**Every night by itself (Windows Task Scheduler):**
1. Start menu → **Task Scheduler** → **Create Basic Task** → name `Urban Tandoor backup` → **Daily**, 03:00.
2. Action **Start a program**:
   * Program: `D:\urban tandoor\urban_tandoor_mongo\.venv\Scripts\python.exe`
   * Arguments: `-m app.backup create --out "D:\UrbanTandoorBackups"`
   * Start in: `D:\urban tandoor\urban_tandoor_mongo`
3. Finish. Right-click the task → **Run** once, and check a new file appears in the folder.
It reads `BACKUP_PASSPHRASE` and `MONGODB_URI` from your `.env`. The PC must be on at that time.

### Step A6: the monthly restore test
Download a nightly backup: **Actions → Database backup →** a green run **→ Artifacts →** the file (a `.zip`;
right-click → *Extract All* gives the `.utbak` file). Or use one from your `backups` folder.
```powershell
python -m app.backup verify "backups\urban_tandoor-2026-12-12_021700.utbak"
python -m app.backup test-restore "backups\urban_tandoor-2026-12-12_021700.utbak"
```
`verify` needs no database. `test-restore` writes into a scratch database called `urban_tandoor_restore_test` and
deletes it again, so it needs the **read-write** `MONGODB_URI` in your `.env` (not `backup_reader`), and some free space:
on M0 the scratch copy briefly needs as much room as your data (the limit is 512 MB).
You should see `Restore test passed: all … collections came back complete. Scratch database deleted.`

### Step A7: restoring for real (only when something went wrong)
**Safe first:** restore into a NEW database and look at it before touching the live one.
```powershell
python -m app.backup restore "backups\urban_tandoor-2026-12-12_021700.utbak"
# -> Restored … documents into 'urban_tandoor_restore'.
```
To look at it, set `MONGODB_DB=urban_tandoor_restore` in `.env` and open the staff app (set it back afterwards).

**Over the live data:** stop the apps first (Ctrl+C, and *Reboot*/stop on Streamlit Cloud), so nobody adds an order
halfway through. Then:
```powershell
python -m app.backup restore "backups\urban_tandoor-2026-12-12_021700.utbak" --into urban_tandoor --replace
# This EMPTIES … collections in 'urban_tandoor' and fills them from the backup of 2026-12-12T02:17:00+05:00.
# Type the database name (urban_tandoor) to go ahead: urban_tandoor
```
Everything made after the backup (orders, payments, stock moves) is lost, so use the newest good backup.
Collections are emptied, not deleted, so the Atlas vector-search index on the menu stays. Everyone logs in again.
Afterwards start the apps again.

---------------------------------------------------------------------------------------------------

## Part B: tests on every change

Nothing to set up: the file `.github/workflows/tests.yml` is all it needs. After this pull request:
1. Open any pull request: at the bottom you see **Tests / pytest**, first yellow (running, about 4 minutes), then
   ✓ green or ✗ red. Click **Details** to see which test failed and why.
2. The same runs after every merge into `main`; the **Actions** tab lists them all.

**Recommended: make GitHub refuse to merge a red pull request.**
Settings → **Branches → Add branch protection rule** (newer screens call it *Rulesets → New branch ruleset*) →
branch name `main` → tick **Require status checks to pass before merging** → search for and add **pytest** → **Create**.
From then on the *Merge* button stays grey until the tests pass.

---------------------------------------------------------------------------------------------------

## 2. Good to know

* **GitHub pauses scheduled jobs** in a public repository after 60 days without any commits, and sends you an email.
  Open **Actions → Database backup → Enable workflow** to switch it back on. Scheduled runs can also start a few
  minutes late when GitHub is busy.
* **Cost:** GitHub Actions is free for public repositories. The backups are small (the whole demo database is a few MB).
* **Changing the passphrase:** new backups use the new one; old files still need the old one. Keep both until the old
  files are 14 days old.
* **Size limit:** the backup is built in memory. That is fine for anything that fits in Atlas M0 (512 MB).

---------------------------------------------------------------------------------------------------

## 3. What changed in the code

```
app/backup.py                    NEW  create / verify / test-restore / restore / list (encrypted, checked)
.github/workflows/backup.yml     NEW  nightly backup at 02:17 Pakistan time, kept 14 days
.github/workflows/tests.yml      NEW  pytest on every pull request and every push to main
tests/test_backup.py             NEW  7 tests: every type survives, wrong passphrase, tampering, restore safety, rotation,
                                       command line, the workflow files
requirements-dev.txt             + cryptography, pyyaml
.env.example, .gitignore         BACKUP_PASSPHRASE; backups/ and *.utbak are never committed
```
