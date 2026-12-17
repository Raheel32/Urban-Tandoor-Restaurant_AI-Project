# Deploying the chat assistant (Streamlit Community Cloud + MongoDB Atlas)

Result: a public web link (for example `https://urban-tandoor.streamlit.app`) that anyone can open and chat with.
Cost: free (Streamlit Community Cloud, Atlas M0, Gemini free tier).

```
 visitor's browser ──► Streamlit Community Cloud ──► Gemini API   (chat + embeddings)
   (your public link)   runs streamlit_app.py    └─► MongoDB Atlas (read-only user)
                              ▲
                              └── pulls code from your GitHub repo (redeploys on every push)
                                  secrets (passwords, keys) are typed into Streamlit, NEVER stored in GitHub
```

Before you start, check these are already true:
- [ ] The data is loaded in Atlas (`python -m app.ingest` worked): Atlas → Browse Collections shows `menu_items` (118) and `documents` (199).
- [ ] The chat works on your own PC (`streamlit run streamlit_app.py`).
- [ ] The project is in your GitHub repo (see section 2).

---------------------------------------------------------------------------------------------------

## 1. Prepare MongoDB Atlas for the internet

### 1.1 Create a limited database user (important)
The chat page only READS the menu data, but it now also saves chats (session IDs) in ONE collection, `chat_sessions`. So give the
deployed app a user that can read everything and write only that one collection. If its password ever leaks, your menu, stock and
embeddings still cannot be changed or deleted.

Atlas → **Security → Database Access → Add New Database User**
- Username: `chatbot_app`
- Password: **Autogenerate Secure Password** and copy it (or use letters and digits only: special characters must be URL-encoded
  in the connection string).
- Database User Privileges → **Specific Privileges** → add two privileges:
  1. role `read`, database `urban_tandoor`, collection left empty (read everything)
  2. role `readWrite`, database `urban_tandoor`, collection `chat_sessions`
  3. **For real orders (ORDERS.md):** role `readWrite`, database `urban_tandoor`, one privilege each for the collections
     `orders`, `counters` and `branch_stock` (placing an order reserves stock). Skip these and set
     `ORDERS_ENABLED = "false"` if the online chat should only show cart previews.
  4. **For table bookings (RESERVATIONS.md):** also `readWrite` on `reservations` and `table_slots`. Or set
     `RESERVATIONS_ENABLED = "false"`.
  5. **For the message limits (PROTECTION.md):** `readWrite` on `chat_limits`. Without it the chat works, but unlimited.
- **Add User**.

Prefer no saved chats? Use a user with only the first privilege and set `CHAT_PERSIST_SESSIONS = "false"` in the secrets. The page
then works exactly as before, and shows a small note that chats are not saved.

Automatic deletion: run `python -m app.ingest` once on your PC (with your admin user). It creates the expiry index that makes MongoDB delete
saved chats 24 hours after their last message. (The app also tries to create it, and the code ignores expired chats anyway, so nothing
breaks if the index is missing, but old chats would stay in the database.)

### 1.2 Allow Streamlit Cloud to connect
Atlas → **Security → Network Access → Add IP Address → Allow Access From Anywhere** (`0.0.0.0/0`) → Confirm. Wait until it says **Active**.

Why: Streamlit Community Cloud does not give your app a fixed IP address, so you cannot list one. That is acceptable here because the user is
read-only, the password is strong, and the data is demo data. Never do this with a read-write user or real customer data.
(You can delete this entry when you stop showing the demo.)

### 1.3 Build the connection string
Atlas → **Database → Connect → Drivers** → copy the `mongodb+srv://...` string, and replace `<password>` with the new user's password.
You should end up with something like:
```
mongodb+srv://chatbot_readonly:PASSWORD@cluster0.xxxxx.mongodb.net/?retryWrites=true&w=majority
```
Keep it for step 3.

---------------------------------------------------------------------------------------------------

## 2. Put the code on GitHub

The repo root must contain `streamlit_app.py`, `requirements.txt`, the `app/` and `chatbot/` folders and `.streamlit/config.toml`.

```powershell
git add .
git status          # CHECK: .env and .streamlit/secrets.toml must NOT be in the list
git commit -m "Prepare Streamlit Cloud deployment"
git push origin main
```
(If git says "not a git repository", you are in the wrong folder; use the repo folder or the steps from earlier.)
Open your repo on github.com and confirm you can see `streamlit_app.py` at the top level.

**Requirements files:** `requirements.txt` is the small list Streamlit Cloud installs (fast, reliable deploys). For local work with the API,
the ingest job and tests, use `pip install -r requirements-dev.txt`.

---------------------------------------------------------------------------------------------------

## 3. Deploy on Streamlit Community Cloud

1. Go to **share.streamlit.io** → **Continue with GitHub** → authorize Streamlit to read your repositories
   (for a private repo, grant access to that repository).
2. Click **Create app** → **Deploy a public app from GitHub**.
3. Fill in:
   - **Repository:** `Raheel32/Urban-Tandoor-Restaurant_AI-Project`
   - **Branch:** `main`
   - **Main file path:** `streamlit_app.py`
   - **App URL:** choose a name, e.g. `urban-tandoor`
4. Click **Advanced settings**:
   - **Python version:** pick **3.12** (or 3.13). Avoid the newest version if it is offered; packages sometimes lag behind it.
   - **Secrets:** paste the text below with YOUR real values (also in `.streamlit/secrets.toml.example`).
     Keep every line at the top level; do not add `[sections]`.
     ```toml
     MONGODB_URI = "mongodb+srv://chatbot_readonly:PASSWORD@cluster0.xxxxx.mongodb.net/?retryWrites=true&w=majority"
     MONGODB_DB = "urban_tandoor"
     GEMINI_API_KEY = "your-gemini-key"
     GEMINI_CHAT_MODEL = "gemini-3.5-flash-lite"
     GEMINI_EMBED_MODEL = "gemini-embedding-001"
     EMBEDDING_PROVIDER = "gemini"
     VECTOR_SEARCH_MODE = "auto"
     APP_ACCESS_CODE = ""
     MAX_USER_MESSAGES_PER_SESSION = "40"
     MIN_SECONDS_BETWEEN_MESSAGES = "1.5"
     SHOW_LOOKUPS = "true"        # set to "false" once everything works: "true" shows the owner-only diagnostics
     CHAT_PERSIST_SESSIONS = "true"
     CHAT_SESSION_TTL_HOURS = "24"
     ```
5. Click **Deploy**. The first build takes about 2 to 5 minutes while it installs the packages. Watch the log panel (**Manage app**, bottom right).
6. When the chat appears, test: *"What is the price of chicken biryani?"*, *"Chicken biryani mein kya kya hota hai?"*, then ask for a
   cart. The first answer after a long idle can be slower while the app wakes up.

### Updating later
- **Code change:** `git push origin main`. Streamlit redeploys automatically within a minute or two.
- **Secrets change:** app → **Settings → Secrets** → edit → **Save** (the app restarts).
- **Data change** (new menu, prices): re-run `python -m app.ingest` on your PC. The deployed app reads the same Atlas database, so
  it sees the new data within about 30 seconds (the menu is cached briefly). No redeploy needed.
- **App stuck?** **Manage app → ⋮ → Reboot app**.

---------------------------------------------------------------------------------------------------

## 4. Protect the public link

| Risk | Protection in this project |
|---|---|
| Someone changes/deletes your data | Limited Atlas user (1.1): read everything, write only `chat_sessions`. The chat code never writes menu or stock data |
| Your passwords leak from GitHub | Secrets live only in Streamlit's Secrets box; `.env` and `secrets.toml` are in `.gitignore` |
| Strangers burn your Gemini free quota | `APP_ACCESS_CODE` (set a code and share it only with testers), plus a per-session message cap and a minimum gap between messages |
| Customers see internal data | `SHOW_LOOKUPS = "false"` hides the "What I looked up" panel and timings |
| Surprise bills | Keep the Gemini key on the free tier (no billing account attached): at worst it stops answering until the quota resets |

Be honest about the limits: the message cap and delay are per browser session, so refreshing the page resets them. They stop casual
spamming, not a determined attacker. The access code is the real gate if you need one.
If a key or password is ever exposed (pasted in a chat, committed by mistake, shown in a screenshot), **rotate it immediately**: create a new
Atlas user password and a new Gemini key, update the Secrets, delete the old ones.

Saved chats: a session ID acts like a key. Anyone who has the link or the ID can open that chat and cart, so the IDs are long and random
(128 bits, impossible to guess) and chats vanish 24 hours after the last message. Treat session links like passwords, and tell customers not
to type personal details. Customers can press **Delete** in the sidebar to remove their saved chat immediately.

Privacy: customer messages are sent to Google's Gemini API to generate answers, and the app stores no chat history, orders or personal data.
Tell users not to type personal information. The cart is a preview only.

---------------------------------------------------------------------------------------------------

## 4a. The staff app (orders)
Deploy `staff_app.py` as a **second** app from the same repository (Create app → same repo → Main file path
`staff_app.py`). Give it its own Atlas user (`readWrite` on `orders`, `counters`, `branch_stock`, `stock_movements`; `read` on the
rest; for bookings also `tables`, `reservations`, `table_slots`) and **always set `STAFF_ACCESS_CODE`** in its Secrets: without
it anyone with the link can accept or cancel orders. Open the staff app once after deploying: it creates the tables.
For bills and Day Close also give it `readWrite` on `bills`, `day_sessions`, `day_locks` and `cash_moves` (BILLING.md
section 7). For staff logins also `staff_users`, `staff_roles`, `staff_sessions` and `activity_log`, then open the app at once
and create the first admin (STAFF.md section 7). Give the chat app's user `readWrite` on `activity_log` too. For inventory
also `deliveries`, `purchase_orders`, `stock_counts` and `count_locks` (INVENTORY.md section 6). For the AI manager
assistant also `assistant_usage` (ASSISTANT.md section 6); it uses the same `GEMINI_API_KEY`.
Details: **ORDERS.md** section 7.

## 4b. Dish pictures on the deployed app
The deployed app only READS pictures from MongoDB (the limited `read` user is enough). Create them from your PC first
(`python -m app.images generate ...`, see IMAGES.md), check with `python -m app.images status`, then reload the app. Without
pictures the chat works exactly the same, it just shows no picture cards.

## 5. Troubleshooting

| What you see | Cause and fix |
|---|---|
| Build fails while installing packages | Choose Python 3.12 in Advanced settings; confirm `requirements.txt` is at the repo root |
| `ModuleNotFoundError: No module named 'app'` or `'chatbot'` | `streamlit_app.py` must be in the same folder as `app/` and `chatbot/` (the repo root). Check the "Main file path" |
| "The assistant could not start" + `ServerSelectionTimeoutError` / `SSL handshake failed` | Atlas refuses Streamlit's IP: add `0.0.0.0/0` in Network Access and wait until Active (1.2) |
| `bad auth` / `Authentication failed` | Wrong user or password in `MONGODB_URI`; special characters in the password must be URL-encoded; the user needs the `read` role on `urban_tandoor` |
| `GEMINI_API_KEY is not set` | Secret name misspelled, or placed under a `[section]`; keep every line top-level, then Save |
| Chat says "request was rejected (404)... GEMINI_CHAT_MODEL" | Model name retired: change `GEMINI_CHAT_MODEL` in Secrets (try `gemini-3.5-flash-lite`) |
| "AI model is overloaded or too slow" | Google-side; try again, or switch models in Secrets |
| "very busy (rate limit)" | Free-tier quota shared by all visitors; wait a minute |
| Page says the app is asleep | Free apps sleep after inactivity; click "Yes, get this app back up!" (about 30 s) |
| Search answers only by name | Embedding call failed (key/quota); the bot falls back to name matching |
| App shows a red message about the database, or the bot says it has "nothing to show" | The app now checks the data when it starts and names the cause. Set `SHOW_LOOKUPS = "true"` in Secrets while debugging to see the detail (set it back to `"false"` for customers). Causes: **database name** in `MONGODB_DB` differs from the one you loaded; **data never loaded** into this cluster (run `python -m app.ingest` with the admin user, same URI and database); the app's Atlas user **lacks the `read` role** on `urban_tandoor`; or **Network Access** does not list `0.0.0.0/0` yet |
| Sidebar says "This chat can't be saved right now" | The Atlas user lacks `readWrite` on `chat_sessions` (1.1), or set `CHAT_PERSIST_SESSIONS = "false"` |
| "No saved chat was found for that ID" | Wrong ID, or more than 24 hours since the last message |
| Menu shows old data | The menu is cached about 30 s; make sure you re-ran `python -m app.ingest` against the same Atlas database |

To debug a deployed problem: **Manage app → logs**. To reproduce locally with the same settings: copy the secrets into
`.streamlit/secrets.toml` (git-ignored) and run `streamlit run streamlit_app.py`.

## 6. Other places to host it
The same app runs on Hugging Face Spaces (Streamlit SDK), Render or Railway: set the same settings as environment variables, use
`requirements.txt`, and start command `streamlit run streamlit_app.py`. Hosts with a fixed outbound IP let you replace `0.0.0.0/0` in
Atlas with that single IP, which is safer.

**The API (customer app + WhatsApp chatbot)** has its own ready-made setup for Render's free plan: see **docs/RENDER.md**
(`render.yaml`, `requirements-api.txt`).
