# Putting the API online on Render (free plan)

**Result:** the API, which includes the WhatsApp chatbot, runs on the internet at a fixed address like
`https://urban-tandoor-api.onrender.com`, 24/7, **without your PC, uvicorn or ngrok**.

```
Before:  WhatsApp → Meta → ngrok → YOUR PC (uvicorn)                    stops when the PC is off
After:   WhatsApp → Meta → https://urban-tandoor-api.onrender.com       always reachable
                                  │
                                  ├─► MongoDB Atlas  (already online)
                                  └─► Gemini         (already online)
```

| | |
|---|---|
| Cost | **Free** (Render free plan, Atlas M0, Gemini free tier, Meta test number) |
| Files | `render.yaml` (how Render runs the API), `requirements-api.txt` (what it installs) |
| Updates | Every push to `main` on GitHub goes online by itself |

**The free plan sleeps.** After **15 minutes** with no requests the server pauses, and the next request wakes it in
**about a minute**. A WhatsApp message sent while it sleeps gets its answer about a minute late. Meta may send the same
message again in the meantime; the bot answers each message only once. Section 7 shows how to keep it awake.

---

## 1. MongoDB Atlas: let Render in

Render's free plan has no fixed internet address, so Atlas must accept connections from anywhere. The protection is then
a **strong password on a user made just for the API**.

### 1.1 A database user for the API
Atlas → **Security → Database Access → Add New Database User**
1. **Authentication:** Password. Username: `render_api`
2. Click **Autogenerate Secure Password** and copy it somewhere safe. It contains only letters and digits, so it works
   in the link as it is.
3. **Database User Privileges → Specific Privileges → Add Specific Privilege:** role **`readWrite`**, database
   **`urban_tandoor`**, collection left empty. The API writes orders, chats, bookings and more, but only in this one
   database.
4. **Add User**.

### 1.2 Allow connections from anywhere
Atlas → **Security → Network Access → Add IP Address → Allow Access From Anywhere** (`0.0.0.0/0`) → **Confirm**.
Wait until it says **Active**.

### 1.3 The connection link
Atlas → **Database → Connect → Drivers** → copy the `mongodb+srv://…` link, and put `render_api` and its password in
it:
```
mongodb+srv://render_api:THE-PASSWORD@cluster0.xxxxx.mongodb.net/?retryWrites=true&w=majority
```
Keep it for step 3. Don't share it.

---

## 2. Make a Render account
Go to **render.com** → **Get Started** → **Sign up with GitHub**, and allow Render to see your repository
`Raheel32/Urban-Tandoor-Restaurant_AI-Project`.

## 3. Create the service from the Blueprint
1. Render dashboard → **New +** → **Blueprint**.
2. Pick the repository **Urban-Tandoor-Restaurant_AI-Project**, branch **main**.
3. Render reads `render.yaml` and shows the service **urban-tandoor-api**. It asks for the secret values. Type them in
   (they stay in Render, never in GitHub):

   | Key | Value |
   |---|---|
   | `MONGODB_URI` | the link from step 1.3 |
   | `GEMINI_API_KEY` | the same as in your `.env` |
   | `WHATSAPP_TOKEN` | your **permanent** system-user token (the same as in `.env`) |
   | `WHATSAPP_PHONE_NUMBER_ID` | the same as in `.env` |
   | `WHATSAPP_VERIFY_TOKEN` | the same as in `.env` (e.g. `urbantandoor2027`) |
   | `WHATSAPP_APP_SECRET` | the same as in `.env` |

   ⚠️ Only the value, with no spaces or notes after it.
4. Click **Apply**. Render installs everything and starts the API (3–5 minutes the first time). Under the service →
   **Logs**, wait for `Application startup complete`.

`STAFF_API_KEY` is made by Render (a long random key). It keeps the API's staff routes closed on the internet. You only
need it if a back-office tool calls the API with the `X-Staff-Key` header; you'll find it under **Environment**.

## 4. Check it works
Open in your browser (use the address Render shows at the top of the service; it may have extra letters if the name
was taken):
```
https://urban-tandoor-api.onrender.com/health
```
You should see `{"status":"ok","database":"urban_tandoor",…}`. ✅

Then:
```
https://urban-tandoor-api.onrender.com/whatsapp/webhook?hub.mode=subscribe&hub.verify_token=urbantandoor2027&hub.challenge=12345
```
It should show **12345**.

## 5. Point Meta at Render (once)
Meta → your app → **Use cases → Customize (WhatsApp) → Step 2. Production setup → Configure Webhooks**:
- **Callback URL:** `https://urban-tandoor-api.onrender.com/whatsapp/webhook` (your Render address)
- **Verify token:** the same words (`urbantandoor2027`)
- **Verify and save**. The **messages** field stays subscribed.

Tip: open `/health` just before clicking **Verify and save**, so the server is awake. Meta only waits a few seconds.

## 6. Switch off the PC version
Close **ngrok** and **uvicorn** on your PC: they're not needed for WhatsApp any more. Send **"hi"** to the test number.
The answer now comes from Render.

The **staff app** (`streamlit run staff_app.py`) still runs on your PC and uses the same Atlas database. Accepting an
order or replying in Live chats still reaches the customer's WhatsApp, because your PC's `.env` has the WhatsApp
lines too.

## 7. Optional: keep it awake
The free plan gives **750 hours a month**, enough for one service running all month (about 744 hours). To stop it from
sleeping, let a free "uptime" service call `/health` every 10 minutes:
1. **cron-job.org** (free account) → **Create cronjob**.
2. **URL:** `https://urban-tandoor-api.onrender.com/health`, **every 10 minutes** → **Create**.

If you run other free services on Render, they share the 750 hours. Without this, the bot still works; it is only slow
on the first message after a quiet spell.

## 8. Updating later
- **New code:** merge a pull request into `main`. Render puts it online by itself (watch **Events** / **Logs**).
- **A setting:** Render → your service → **Environment** → edit → **Save changes**. Render restarts the API.
  Anything else you changed in your PC's `.env` (for example `RESTAURANT_PHONE`) must be added here too, or Render uses
  the default.

## 9. Troubleshooting

| What you see | Fix |
|---|---|
| Build fails: `No matching distribution` | Look at the red line in **Logs**; send it to me |
| `/health` gives an error or times out | Atlas Network Access is not `0.0.0.0/0` **Active**, or `MONGODB_URI` is wrong (password, user name) |
| `/whatsapp/webhook?...` says "does not match" | `WHATSAPP_VERIFY_TOKEN` in Render ≠ the words in the link (check for spaces) |
| Meta: "callback URL … couldn't be validated" | Open `/health` first (wake it), then **Verify and save** again |
| WhatsApp "hi" gets no answer | Render → **Logs**: `401 The signature does not match` = wrong `WHATSAPP_APP_SECRET`; `Meta answered 401` = wrong or expired `WHATSAPP_TOKEN` |
| The first answer is slow | The free plan was asleep (section 7) |
| Service "Suspended" | The 750 free hours ran out for this month (too many free services) |

## Moving to a paid plan later
For real customers, Render → service → **Settings → Instance type** → a paid plan (no sleeping). Nothing else changes.
