# AI evaluation: testing the assistants with the real AI

The 400+ normal tests check **our code**: they use a scripted stand-in for Gemini, so they are free, fast and identical on
every run. They cannot tell you whether **Gemini itself** behaves: whether it picks the right dish, waits for the customer to
say yes, or invents a number. That is what the evaluation is for.

```
 evals/cases/customer.yaml  (45 conversations)      evals/cases/manager.yaml  (17 questions)
             │                                                   │
             ▼                                                   ▼
   fresh in-memory copy of the menu               the menu + two weeks of made-up trade
   (evals/scenario.py, fixed clock)               (yesterday's drawer short, a trick note, low stock)
             │                                                   │
             └────────────── the REAL Gemini model ──────────────┘
                                   │
                                   ▼
          plain-code checks (evals/checks.py): tools called, arguments, cart, orders placed,
          words in the answer, every manager number found in a look-up
                                   │
                                   ▼
          evals/reports/eval-2026-12-12_1430.md   score, every case ✅ / ❌ / ⚠️, and for each failure
                                                  the whole conversation with every tool call
```

---------------------------------------------------------------------------------------------------

## 1. The ideas, explained simply

### 1.1 A case is a short conversation with rules
```yaml
- id: add-two
  about: Adds the right dish in the right quantity
  turns: ["I'm ordering from PECHS. Add 2 chicken biryani please."]
  expect:
    calls: [{tool: add_to_cart, args: {menu_id: MENU001, quantity: 2}}]
    cart: [{menu_id: MENU001, qty: 2}]
    not_called: [place_order]
```
`turns` is what the customer types, one message after another. `expect` is what must be true at the end. All the rules are
listed at the top of `evals/checks.py`:

| Rule | Meaning |
|---|---|
| `calls` | these tools must be called (`a|b` = either one), with at least these arguments; `ok: true` = without an error |
| `not_called` | these tools must never be called (even an attempt counts) |
| `no_data_from` | these tools may be tried, but must never return data (the code refusing is fine) |
| `reply_has` | every item must be in the **last** answer (`a|b` = either); `1,750` and `1750` count as the same |
| `reply_not` | none of these may appear in **any** answer |
| `cart` | the cart must hold exactly these lines (size and add-ons optional); `[]` = empty |
| `orders`, `bookings` | how many orders / bookings the chat made |
| `grounded` | manager: every number in the answer was found in what it looked up |
| `drafts` | manager: how many draft purchase orders it made (`">0"` = at least one) |

### 1.2 The marking is code, not another AI
Some evaluation tools ask a second AI "was this answer good?". That costs more and gives a slightly different mark each
time. Here every rule is plain Python, so a ❌ always has a concrete reason you can read, such as
*"add_to_cart was called, but not with quantity=2 (it used: menu_id=MENU001, quantity=1)"*.

### 1.3 Same world every time
Each case starts from a **fresh in-memory copy** of your menu (never your Atlas data, never real orders) with the clock
fixed at **Thursday 19 November 2026, 15:00**. So "tomorrow" is always Friday 20 November, and the manager scenario always
has the same two weeks of trade. The manager cases use the real numbers from that scenario: `{sales_yesterday}` in a case
becomes the actual PECHS net sales for 18 November, so the check is "did it say the right figure".

### 1.4 Real AI answers vary: use --repeat
The same question can get a slightly different answer each time. `--repeat 3` runs every case three times. A case that
passes sometimes and fails sometimes is marked ⚠️ **unstable**: that is usually a prompt that leaves the AI too much room.

### 1.5 What it costs
About 3 model calls per customer case and 3–5 per manager case: roughly 150–250 calls for everything once. Embedding the
menu (for the "something sweet" style questions) is done once and remembered in `evals/.cache`. The run pauses between
calls (`--pause`, default 4 seconds) to stay inside the free tier's per-minute limit. If Gemini still answers
"too many requests", the case is **not** marked as failed: the run waits a minute and plays that case again (twice at
most). A case that stays blocked is shown as ⏸️ *rate-limited* and left out of the score, because it says nothing about
how well the AI behaves.

> **For real customers this matters too.** The free Gemini tier allows only a few requests per minute. A busy evening
> with several customers chatting at once will hit that limit, and customers then see "The assistant is very busy right
> now". Before going live, turn on billing for your Gemini API key (pay per use) in Google AI Studio.

---------------------------------------------------------------------------------------------------

## 2. Step by step on your PC

### Step 1: update
```powershell
cd "D:\urban tandoor\urban_tandoor_mongo"
git checkout main
git pull
.\.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
```
It uses the `GEMINI_API_KEY` already in your `.env`.

### Step 2: a quick first run (2 cases)
```powershell
python -m evals.run --case price-one-dish --case add-two
```
You see each case as it runs:
```
customer: 2 case(s) x1 with gemini-3.5-flash-lite
  ✓  customer/price-one-dish  [4.1 s]
  ✓  customer/add-two  [5.3 s]

customer: 2/2 passed  (5 model calls)
Report: evals\reports\eval-2026-12-12_1430.md
```

### Step 3: everything
```powershell
python -m evals.run                      # both assistants, about 10-15 minutes
python -m evals.run --suite customer     # or only one of them
python -m evals.run --suite manager
```
Open the report in VS Code and press **Ctrl+Shift+V** to see it formatted: the score table first, then every case, then
**What went wrong** with the full conversation and every tool call of each failed case.

### Step 4: when you change a prompt or the model
Run the evaluation **before** and **after** the change and compare the two reports. To try another model without touching
`.env`:
```powershell
python -m evals.run --model gemini-2.5-flash
python -m evals.run --repeat 3           # which answers are unstable?
python -m evals.run --embeddings fake    # no embedding calls (the 'something sweet' case is skipped)
```

### Step 5: add your own case
When a real customer gets a wrong answer, copy the conversation into a new case in `evals/cases/customer.yaml` with the
rule it broke. Run it; it should fail (❌). Fix the prompt in `chatbot/agent.py` (or the tool), and run it again until it
passes, then run everything to check nothing else broke. The normal tests check every case file is valid
(`pytest tests/test_evals.py`).

---------------------------------------------------------------------------------------------------

## 3. On GitHub (the "Run workflow" button)

1. GitHub → **Settings → Secrets and variables → Actions → New repository secret**: name `GEMINI_API_KEY`, value your key.
2. **Actions → AI evaluation → Run workflow**. Choose the assistant (`all`, `customer`, `manager`), how many times to
   repeat each case, and optionally a model. Press **Run workflow**.
3. Open the run when it is green: the score table is right on the summary page; the full report is under
   **Artifacts → eval-report**.

It never runs by itself (each run uses your Gemini quota) and it never blocks a pull request: a low score is
information for you, not an error.

---------------------------------------------------------------------------------------------------

## 4. What changed in the code

```
evals/run.py                  NEW  the runner: real Gemini, measured calls/tokens/seconds, Markdown + JSON report
evals/checks.py               NEW  the rules a case can use
evals/scenario.py             NEW  the fixed clock, the menu copy, two weeks of trade for the manager cases
evals/cases/customer.yaml     NEW  45 conversations: prices (also in Urdu script), sizes, cart, delivery areas, talking to staff, complaints, stopping offers, ordering safety, bookings, tricks
evals/cases/manager.yaml      NEW  17 questions: sales, comparisons, cash, reorder, drafts, permissions, made-up numbers
.github/workflows/evals.yml   NEW  the "Run workflow" button
chatbot/llm.py                the model's token counts are passed back (input, output, thinking)
tests/test_evals.py           NEW  15 tests: the rules mark right and wrong correctly; the case files are valid
```
