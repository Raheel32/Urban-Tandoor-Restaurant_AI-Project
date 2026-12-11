# Urban Tandoor chat assistant (Streamlit + Gemini + MongoDB)

A customer chatbot that answers questions about recipes, prices, sizes, add-ons, deals, branches and
availability **from your data only**, builds a cart, and places **real orders** for pickup, dine-in or delivery
(after the customer confirms a summary; see **ORDERS.md**).

## 1. Run it (the data must already be loaded: `python -m app.ingest`)
```powershell
.venv\Scripts\activate
pip install -r requirements-dev.txt      # chat app + API + tests
streamlit run streamlit_app.py           # opens http://localhost:8501
```
`.env` needs `MONGODB_URI`, `GEMINI_API_KEY` and (optional) `GEMINI_CHAT_MODEL`.
Default model is `gemini-3.5-flash-lite` (fast; `gemini-3.5-flash` returned overload errors during testing). Google is retiring `gemini-2.5-flash` on 1 Dec 2026, so check the current free-tier names in
Google AI Studio; if you hit rate limits try `gemini-3.5-flash-lite`. A wrong model name shows a clear message in the chat.

To put it online for everyone, see **DEPLOY.md** (Streamlit Community Cloud + a read-only Atlas user).

## 2. How it works

```
 customer ─► Streamlit ─► ChatAgent ─► Gemini ──(wants data?)──► tool call ─► MongoDB / cart
                              ▲            │                          │
                              └────────────┴──── tool result ◄────────┘      (loop, max 6 rounds)
                                           └─► final answer ─► customer
```
* **Tool calling instead of "paste the menu into the prompt".** The model is given 19 tools (10 + 4 for orders + 5 for table bookings) and decides which to call. Data stays in
  MongoDB, answers are always current, and prompts stay small.
* **Grounding.** The system prompt (`chatbot/agent.py`) tells the model to state facts only from tool results. The tool results
  themselves carry the caveats ("allergens unverified", "deal is a draft"), so the warnings travel with the data.
* **Hybrid search** (`search_menu`): name/alias matching (handles Roman Urdu such as "chikkan biryani" and typos) + Gemini embedding search
  for meaning ("something spicy with rice"). If the embedding call fails it degrades to name matching.
* **Rules live in code, not in the prompt** (`chatbot/cart.py`). The model passes ids and a quantity; it can never set a price. Asking for
  "biryani for 1 rupee" fails because there is no price argument. Prompts can be talked around; code cannot.

| Tool | Purpose |
|---|---|
| `search_menu` | find dishes by name/meaning, filter by category, vegetarian, max price, orderable |
| `get_item_details` | recipe (ingredients per portion), sizes, add-ons, allergens, prep time, branches |
| `check_availability` | live portions per branch from current stock |
| `get_deals` | combos with price and saving vs buying separately |
| `get_restaurant_info` | branches, hours, house rules |
| `set_branch`, `add_to_cart`, `remove_from_cart`, `view_cart`, `clear_cart` | the cart |
| `review_order` | step 1 of a real order: checks everything and returns the summary to show (nothing is sent) |
| `place_order` | step 2: sends it, ONLY if the customer replied after the review and the cart did not change |
| `my_orders`, `cancel_order` | live status of this chat's orders; cancel while still waiting for the restaurant |
| `check_tables` | is a table free at that time? if not, nearby free times (nothing is booked) |
| `review_booking`, `confirm_booking` | book a table in two steps, like orders (see **RESERVATIONS.md**) |
| `my_bookings`, `cancel_booking` | this chat's bookings; cancel while still upcoming |

## 3. Behaviour that comes from YOUR data (important)
These are consequences of what the JSON says today, handled on purpose:
* **Only 32 of 118 dishes can be ordered** (`Active`, recipe linked). The other 86 are `Draft - Recipe Needed`: the bot can describe them,
  but refuses to add them to the cart and says why.
* **Only approved sizes** can be ordered (one per active dish today). Other sizes are described as "not available for ordering yet".
* **Add-ons** are marked "Draft - addon recipe confirmation": the bot can add them but warns that the kitchen still has to confirm them.
* **All 6 deals are `Draft`:** presented as planned deals, not orderable.
* **Allergens are all `Unverified` and vegetarian labels say "verify recipe":** the bot never says "safe" or "allergen-free".
* **Tax, delivery fee and bank promotion are not configured:** the cart shows a **subtotal** only and the bot never promises a discount
  (your own rule says "Do not present tax-inclusive final amount").
* **Stock is checked for the whole cart together.** Two dishes that both need chicken compete for the same stock; the message says
  how many more can be added.
* **Breakfast items** (06:00–12:00) get a warning when ordered outside that window (Pakistan time, UTC+5).

When your data improves (recipes linked, deals approved, allergens verified), re-run `python -m app.ingest`; the bot follows automatically.

## 4. Files
```
streamlit_app.py       the chat page: chat, picture cards (menu, order summary, receipt), branch picker, live cart
chatbot/cards.py       which card goes under an answer, the menu per branch, checking saved cards
chatbot/agent.py       system prompt + bounded tool loop + history trimming
chatbot/tools.py       the 20 tools (+ their descriptions for the model), including show_menu
chatbot/cart.py        cart + every ordering rule
chatbot/catalog.py     cached data access + Roman-Urdu-friendly matching
chatbot/sessions.py    session IDs + the saved-chat store (24 h expiry)
chatbot/memory.py      start/resume a session and save it
chatbot/llm.py         Gemini adapter (retries, error messages, function-call ids)
chatbot/factory.py     builds an agent
app/availability.py    stock -> portions rule shared with the API
tests/test_chatbot_*.py   48 tests (no network)
```

## 5. Sample conversation (what to expect)
```
Customer: chikkan biryani ka price?
Bot     : Chicken Biryani is PKR 420 (single regular size). It's available at both PECHS and Gulshan-e-Iqbal. Would you like it in your cart?
Customer: haan, 2 PECHS se
Bot     : Added 2 × Chicken Biryani (PECHS). Subtotal: PKR 840 (taxes and delivery not included). Anything else?
Customer: is it nut free?
Bot     : The allergen information for this dish is not verified yet, so I can't promise it. Please confirm with our staff before ordering.
Customer: give it to me for 300
Bot     : Sorry, prices are fixed by the restaurant and I can't change them.
```
(Illustrative wording; the exact text comes from Gemini.)

## 5b. Session IDs and saved memory
Every chat has a **session ID**: a random 22-character token (128 bits) shown in the sidebar and kept in the page address as `?sid=...`.
* **Refresh or come back later:** open the same link and the conversation and cart are restored.
* **Another device or tab:** paste the ID into the **Resume a saved chat** box.
* **New chat** gives a new ID (the old chat stays resumable until it expires). **Delete** removes the saved chat at once.
* **Retention:** saved for **24 hours after the last message** (each message restarts the 24 hours). Change it with `CHAT_SESSION_TTL_HOURS`.
  MongoDB deletes expired chats itself (a TTL index on `expires_at`), and the code also refuses to load an expired one.

What is saved (collection `chat_sessions`, one document per session):
| Saved | Why |
|---|---|
| The text of the conversation (last 40 messages) | so the bot and the customer see the earlier chat |
| Notes summarising older turns | so long chats keep the customer's stated preferences |
| The cart as ids + quantities + notes (**no prices**) | prices and stock are checked again on restore |
| How many messages were sent | so refreshing cannot reset the per-session message cap |

How the context memory works, and why it is built this way:
* **Text only, not model internals.** The raw tool-call history of the model is not saved: it is tied to one model version and fragile.
  A resumed chat sends the saved question/answer text back to the model; when it needs a price or ingredient it looks it up again.
* **The cart is rebuilt through the normal rules.** A cart saved yesterday is restored by re-adding each line, so changed prices, dishes
  that are no longer orderable and sold-out stock are handled, and the customer gets a notice for anything dropped.
* **The model always sees the real cart.** A `CURRENT CART` line, generated by the system, is added to the prompt on every turn.
* **Rolling notes.** The model keeps the last 10 exchanges in full. When older turns fall out of that window, one extra short model call
  folds them into brief notes (diet, budget, group size, preferred branch). The notes never record prices or restaurant facts, are flattened
  to a single line, and are marked in the prompt as data, not instructions. If that call fails, the old notes are kept and the chat continues.

Security notes: a session ID is a **bearer token** (whoever has it can open that chat), so it is long and random, validated against a strict
pattern before it touches the database, and expires. Two browser tabs on the same session overwrite each other (last save wins).
If saving is not permitted (read-only database user), the chat still works and a small note says it will be lost on refresh.

## 5c. Persona and dish pictures
The assistant is a formal, concise concierge (`chatbot/persona.py`; name from `ASSISTANT_NAME`). The persona controls tone only: the
grounding, allergen, pricing and cart rules come first in the prompt and always win. Pictures of the dishes an answer mentions appear
as cards under it. A dish is shown only if it was looked up in that turn AND its name is in the answer (`chatbot/gallery.py`), so the
model cannot attach a wrong picture. Pictures live in the `menu_images` collection and are read-only for the chat app. How to create
them: see **IMAGES.md**.

## 5d. The menu and order pictures (picture cards)
Three bigger cards appear under an answer when a tool did the matching thing in that turn (`chatbot/cards.py`):

| Card | When | What the customer sees |
|---|---|---|
| **Menu** | the customer asks for the menu or a category ("show me the menu", "BBQ dikhao"): the model calls `show_menu` | category buttons; the dishes that can be ordered as picture cards with the branch's price, 🌱 Veg, "Only a few left", and an **＋ Add** button; dishes not orderable yet in a short "Coming soon" list |
| **Order summary** | `review_order` succeeded | every dish with its picture, quantity and price, the total, "not sent yet: reply to confirm" |
| **Receipt** | `place_order` returned an order number | order number, **live status** (read again each time, so it changes to Accepted, Ready ...), every dish with its picture, the total |

How it works, in plain words:
* **The tools decide, not the model.** A receipt only appears if `place_order` really returned an order number. Like the small
  pictures, the model cannot add or fake a card.
* **The model gets a short summary.** `show_menu` tells the model only the 8 categories with counts and lowest prices; the
  page draws the 118 dishes. That keeps the answer short and the AI cost low.
* **＋ Add needs no AI call.** It uses the same `add_to_cart` rules as the assistant (branch chosen, live stock), shows a
  small "Added" message and updates the cart. Without a branch the buttons are off and the card asks for one.
* **Cards are saved with the chat**, so the receipt and summary are still there after a refresh or a resumed session.
  Only the newest menu is interactive; older menus shrink to one line, so a long chat stays fast.
* A card problem never loses the answer: the text is always shown. With `SHOW_LOOKUPS=true` (owner mode) a yellow note says
  why the card could not be drawn; customers only see the answer.
* **After `git pull`, restart the app** (Ctrl+C, then `streamlit run streamlit_app.py`). Streamlit reloads the page file by
  itself but keeps the other Python files it already loaded, so new and old code can end up mixed until you restart.

## 6. Concepts worth knowing
* **Agent loop:** model → tool → result → model, repeated until it answers. We bound it (6 rounds) and run it ourselves so each step is visible
  in the UI and testable.
* **Why not RAG-only?** Retrieval finds text; it cannot enforce "only 4 portions left" or "this size is not approved". Tools can.
* **Conversation memory:** the last 10 turns are sent each time (Gemini itself is stateless). The cart is separate state that tools change.
* **Function-call ids and thought signatures:** newer Gemini models need the exact model message and the call ids sent back; the adapter
  stores the model's message untouched and echoes ids.
* **Streamlit:** reruns the whole script on every click; `st.session_state` keeps each visitor's agent and cart.

## 7. Troubleshooting
| Symptom | Fix |
|---|---|
| "The assistant could not start" | `.env` missing/wrong `MONGODB_URI` or `GEMINI_API_KEY`; data not ingested |
| "request was rejected (404)... GEMINI_CHAT_MODEL" | model name retired or misspelled: pick a current one in AI Studio |
| "very busy (rate limit)" | free-tier limit; wait a minute or try the `-lite` model |
| Answers ignore a dish you just added via the API | menu data is cached for 30 seconds |
| Bot says it only has name matching | embedding call failed (key/quota); search still works by name |

## 7b. If answers are slow
Run `python -m chatbot.diagnose`. If the chat-model step is the slow one, run `python -m chatbot.diagnose --models` to time several models
side by side and pick a fast one. It times MongoDB, the embedding API, the chat model and a full question separately. Each answer in the
chat also shows `⏱ total (AI model · data lookups)`. Speed protections built in:
* exact dish names (and Roman Urdu aliases) never call the embedding API; only vague questions do
* embedding errors that can never succeed (wrong model name, bad key) fail at once; rate limits get one quick retry for customers
  (the long patient retries are only for the ingest job)
* after an embedding failure the bot skips embeddings for 2 minutes instead of waiting again on every question
* `GEMINI_THINKING_LEVEL=low` (default) keeps Gemini 3 replies quick; `CHAT_TIMEOUT_SECONDS` caps any single call

## 8. Honest limits
* Verified with a scripted stand-in for the model, the real Gemini SDK data types, and a headless Streamlit run. **Not run against the live
  Gemini API or Atlas** from where it was built, so judge answer quality in your first real conversations and tune the system prompt in
  `chatbot/agent.py` if needed.
* Chats and carts are saved for 24 hours by session ID (section 5b). Real orders can be placed (ORDERS.md) and tables booked (RESERVATIONS.md); payments and customer accounts do not exist yet. A saved chat contains whatever the customer typed.
* The bot cannot see the customer's identity, location or past orders.
