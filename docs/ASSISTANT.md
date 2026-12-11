# AI manager assistant (Phase 6)

Phase 6 adds an **Ask AI** screen to the staff app. A manager types a question in plain English or Roman Urdu and gets a
short answer built from the restaurant's own data, with the source of every number underneath.

| You ask | What it looks up |
|---|---|
| *What is happening right now?* | open orders by stage, the oldest new order, tables, the day's cash, low stock |
| *How did we do this week vs last week?* | the sales report for both periods, with the change already worked out |
| *Which branch did better this month?* | the same report for each branch, side by side |
| *What should I reorder before Friday?* | stock now, how fast each item was used in the last 14 days, what is already on order |
| *Prepare those orders.* | makes **draft** purchase orders, one per supplier (nothing is approved or sent) |
| *Why was cash short yesterday?* | the Day Close: opening cash, cash sales, tips, refunds, voids, cash in/out, the note |
| *Which dishes are not selling?* | the new **Slow sellers** report |
| *What are our busiest hours?* | the new **Busiest hours and days** report |
| *Who gave the most discounts? What did Sana do today?* | the discounts/voids report and the activity log |
| *Kal PECHS ki sale kitni thi?* | the same as in English; it answers in Roman Urdu |

```
 manager ──question──► Ask AI screen / POST /assistant/ask
                              │
                              ▼
                  app/assistant.py  ManagerAssistant.ask()
                   1. may this person use it? (assistant.use)       ── no ──► "Your role cannot use the AI assistant"
                   2. questions left today?   (assistant_usage)     ── no ──► "You have used today's 100 questions"
                   3. the loop (chatbot.agent.tool_loop):
                        Gemini ──"call report(sales, PECHS, 1-7 Dec)"──► ManagerTools ──► app/reports.py ─► MongoDB
                        Gemini ◄──────── {"source": ..., "totals": ..., "rows": ...} ──────┘
                        ... (at most 8 rounds) ...
                        Gemini ──► the answer text
                   4. check_numbers(): every number in the answer must appear in what the tools returned
                   5. activity log: "Asked the AI assistant"
                              │
                              ▼
            answer  +  "What I looked up" (source, rows, chart)  +  drafts made  +  numbers it could not check
```

---------------------------------------------------------------------------------------------------

## 1. The ideas, explained simply

### 1.1 The AI never sees the database
A language model is good with words and bad at remembering numbers: if you ask it "what were our sales?" it will happily
invent a believable figure. So the model is never given the data directly. Instead it gets a short list of **tools**
(functions with a name, a description and parameters), exactly like the customer chat in Phase 1:

```json
{"name": "report", "description": "Run one of the restaurant's reports for a date range ...",
 "parameters": {"name": "sales | items | slow_items | orders | busy | ...", "branch": "...", "date_from": "...", "date_to": "..."}}
```

The model answers "please call `report` with name=sales, branch=PECHS, 2026-12-01 to 2026-12-07". **Our Python code**
runs the real report (the same code as the Reports screen), sends the result back, and only then does the model write the
answer. This is called **tool calling**, and answering only from tool results is called **grounding**.

### 1.2 It can only see what you can see
Every tool checks the person's **own** permissions and branches before it runs:

| Tool | Needs | What it does |
|---|---|---|
| `report` | `reports.view` | any of the 14 reports for any dates |
| `compare_periods` | `reports.view` | one report for two date ranges, with the change and % worked out |
| `compare_branches` | `reports.view` | one report for every branch you can see, with who is highest and the difference |
| `today` | `orders.view` or `reports.view` | the live snapshot (cash only with `day.manage` or `reports.view`, stock only with `inventory.view`) |
| `day_close_check` | `day.manage` or `reports.view` | all the cash facts of one day |
| `reorder_plan` | `inventory.view` | what to buy so nothing runs out before a date |
| `activity` | `activity.view` | who did what, filtered by person, kind or number |
| `draft_purchase_orders` | `purchasing.manage` | the **only action**: DRAFT purchase orders from the reorder plan |

A tool your role cannot use is not even shown to the model. A manager who is set up for PECHS only gets "your account is
not set up for Gulshan" if they ask about Gulshan, exactly like the other screens.

### 1.3 The tools do the arithmetic, then the answer is checked
Models make arithmetic mistakes, so the model is told not to do any. *This week vs last week* goes through
`compare_periods`, which returns the change and the percentage already calculated (with `Decimal`, like all money in this
project). If the two periods have different lengths (4 days this week vs 7 last week), the result carries a warning so the
model has to say so.

After the answer is written, `check_numbers()` reads every number of 10 or more in it (dates, times and bill numbers are
skipped) and looks for it in what the tools returned. Small rounding is allowed (12.3 % may be written as 12 %). Anything
it cannot find appears under the answer:

> ⚠️ I could not find these numbers in what I looked up: 3,400. Check them on the Reports screen before acting on them.

### 1.4 "Why" questions get facts, not guesses
For *Why was cash short yesterday?* the `day_close_check` tool returns everything that moves cash: opening cash, cash
sales and tips, cash refunds, voided bills, cash put in or taken out (with who approved it), expected vs counted, and the
note written at Close Day. The model is told to list the facts that could explain it and what to check, and never to state
a cause as certain.

### 1.5 Drafts only
`draft_purchase_orders` uses the same reorder plan you were shown and makes one **DRAFT** purchase order per supplier,
written by your name with the note *Prepared by the AI assistant*. A draft changes no stock and sends nothing. A manager
still checks, approves and sends it on the **Purchasing** screen (Phase 5). The model may only use it when you clearly ask
("prepare the orders"), it can make drafts once per question, and items already on an open order are never ordered twice.

### 1.6 The reorder plan: how fast is stock used?
For every ingredient at the branch: **use per day** = what completed orders used in the last 14 days ÷ 14.
**Days left** = available ÷ use per day. An item is on the plan when it is already low or out, *or* when what is available
plus what is already on order will not last until the date you named. The amount to buy brings it back to its target
stock (or enough for the days until that date plus one, whichever is more), rounded to whole pieces or 0.1 kg/litre.
*Use per day* needs a few days of completed orders; on a fresh database only items that are already low appear.

### 1.7 Cost guard: a daily limit
Each question costs a few model calls (usually 2 to 4: one or two look-ups, then the answer). Every person may ask
`ASSISTANT_DAILY_LIMIT` questions a day (100 by default). The counter is one small document per person per day in
`assistant_usage`, increased with **one atomic update** that only matches while the count is below the limit, so two
questions sent at the same moment can never both slip past it. A question that fails (the AI is busy, no internet) does
not count. MongoDB deletes the counters by itself after two days (a TTL index, like chat sessions).

### 1.8 Everything is logged
Every question goes into the activity log as **Asked the AI assistant**, with the question, the look-ups it used and any
drafts it made. See it on the **Activity** screen (choose *AI assistant*).

---------------------------------------------------------------------------------------------------

## 2. Who may use it (defaults)

| Permission | Admin | Manager | Kitchen | Cashier | Host | Waiter |
|---|:-:|:-:|:-:|:-:|:-:|:-:|
| `assistant.use`: Ask AI screen and `/assistant` | ✓ | ✓ | | | | |

**Upgrading a Phase 5 database:** the first time the app starts with Phase 6, the manager role receives `assistant.use`
once (admins always have everything). If an admin takes it away later, it stays away. You can give it to another role on
the **Staff** screen; that role then only gets the tools its other permissions allow (a kitchen account with
`assistant.use` gets `today` and `reorder_plan`, nothing about money).

---------------------------------------------------------------------------------------------------

## 3. Settings (.env)

```ini
# ---- AI manager assistant (see docs/ASSISTANT.md) ----
ASSISTANT_MODEL=                # empty = the same Gemini model as the customer chat (GEMINI_CHAT_MODEL)
ASSISTANT_DAILY_LIMIT=100       # questions per person per day (0 = no limit)
ASSISTANT_MAX_STEPS=8           # look-up rounds allowed per question
ASSISTANT_MAX_TURNS=6           # earlier questions remembered in one conversation
ASSISTANT_MAX_INPUT_CHARS=500
```

It uses the same `GEMINI_API_KEY` as the customer chat. Nothing else is needed.

---------------------------------------------------------------------------------------------------

## 4. Step by step on your PC (Windows PowerShell)

### Step 1: update and test
```powershell
cd "D:\urban tandoor\urban_tandoor_mongo"
git checkout main
git pull
.\.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
pytest -q
```
The tests never call Gemini: a scripted stand-in plays the model's part, so they run offline.

### Step 2: start the staff app
If it was already running, stop it first (**Ctrl+C**) so it loads the new code.
```powershell
streamlit run staff_app.py --server.port 8502
```
Log in as an admin or a manager. **Ask AI** is in the list of screens on the left.

### Step 3: ask your first question
Click one of the example buttons, for example **What is happening right now?**, or type your own question at the bottom.
You get:
* a short answer that says which branch and which dates it is about;
* **🔎 What I looked up**: open it to see the source of every number, the rows behind it and a chart where one helps;
* *Questions left today* at the top.

Follow-up questions remember the conversation: ask *How did we do this week vs last week?*, then simply *And Gulshan?*.
**New chat** starts again. The branch chosen in the sidebar is what "here" and "this branch" mean.

### Step 4: try a "why" question
Ask *Why was cash short yesterday?* If no day was closed yesterday it says so; otherwise it lists the cash facts of that
day. Compare them with the **Day Close** screen: they are the same numbers.

### Step 5: let it prepare purchase orders
Ask *What should I reorder before Friday?* Look at the list, then say *Prepare those orders*. A green box shows the draft
numbers (`PO-2026-…`). Open **Purchasing**: the drafts are there with the note *Prepared by the AI assistant*. Check the
amounts, **Approve**, then **Send**, as in Phase 5.

### Step 6: see it in the activity log
Open **Activity**: each question appears as *Asked the AI assistant* with what it looked up.

### Step 7: the two new reports
The **Reports** screen has two new reports that the assistant also uses:
* **Slow sellers**: dishes you can order that sold the least in the dates (zero first), with the date each last sold.
* **Busiest hours and days**: orders placed and guests seated per hour, and the average per weekday.

The **Orders by type** report also gained *average delivery minutes* (sent out → delivered) and the slowest prep time.

---------------------------------------------------------------------------------------------------

## 5. The API (PowerShell)

```powershell
$login = Invoke-RestMethod -Method Post http://127.0.0.1:8000/auth/login -ContentType "application/json" `
         -Body '{"username": "owner", "pin": "your-pin"}'
$h = @{ Authorization = "Bearer $($login.token)" }

# questions left today and the look-ups your role allows
Invoke-RestMethod http://127.0.0.1:8000/assistant -Headers $h

# ask
$body = @{ question = "How did PECHS do this week vs last week?"; branch_id = "PECHS" } | ConvertTo-Json
$r = Invoke-RestMethod -Method Post http://127.0.0.1:8000/assistant/ask -Headers $h -ContentType "application/json" -Body $body
$r.answer
$r.sources

# a follow-up: send the earlier question and answer back (the API remembers nothing by itself)
$body = @{ question = "And Gulshan?"; history = @(@{ question = "How did PECHS do this week vs last week?"; answer = $r.answer }) } |
        ConvertTo-Json -Depth 4
Invoke-RestMethod -Method Post http://127.0.0.1:8000/assistant/ask -Headers $h -ContentType "application/json" -Body $body
```

| Status | Meaning |
|---|---|
| 200 | the answer (`error: true` inside means the AI could not finish; that question did not count) |
| 403 | your role has no `assistant.use`, or the branch is not yours |
| 404 | unknown branch |
| 429 | today's questions are used up |
| 503 | the AI is not available (for example `GEMINI_API_KEY` is missing) |

---------------------------------------------------------------------------------------------------

## 6. Putting it online

* **Streamlit Cloud (staff app):** nothing new in Secrets unless you want to change the settings above
  (`ASSISTANT_DAILY_LIMIT = "100"`). It uses the `GEMINI_API_KEY` that is already there.
* **Staff app Atlas user:** add `readWrite` on `assistant_usage` (the daily counters). It already writes
  `activity_log` and `purchase_orders`.

---------------------------------------------------------------------------------------------------

## 7. What changed in the code

```
app/assistant.py            NEW  the tools, the grounding check, the daily limit, ManagerAssistant
app/routers/assistant.py    NEW  GET /assistant, POST /assistant/ask
chatbot/agent.py            the question-and-tools loop moved into tool_loop(), shared by both assistants
app/reports.py              + slow_items, busy; orders: delivery minutes and slowest prep
app/inventory.py            + reorder_plan (speed of use) and create_pos_from_plan (DRAFT orders)
app/staff.py                + assistant.use (admins and managers)
app/config.py, activity.py, indexes.py, main.py      settings, "Asked the AI assistant", the TTL index, the router
staff_app.py                Ask AI screen; two new reports
tests/test_assistant.py     NEW  19 tests
```

---------------------------------------------------------------------------------------------------

## 8. Limits

* **It can be wrong.** The number check catches figures that were not looked up, but not a correct number put in the wrong
  sentence. For decisions that matter, open *What I looked up* or the Reports screen.
* **It reads; it does not do.** Apart from draft purchase orders it cannot change anything: no approving, sending, paying,
  refunding, discounts or staff changes. Ask it, and it tells you which screen to use.
* **One branch at a time for live, cash and stock questions.** Reports and comparisons can cover all your branches.
* **Use per day needs history.** With few completed orders in the last 14 days, the reorder plan only lists items that are
  already low.
* **The API keeps no conversation.** Send earlier questions and answers in `history` for follow-ups.
