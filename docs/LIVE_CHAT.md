# Talk to staff (live chat)

A customer can ask for a real person at any time. The assistant then goes quiet, and a staff member answers from the
staff page. The rules are in `app/livechat.py`.

```
bot answers ── customer taps "👤 Staff se baat karein" (or asks the assistant) ──► waiting   (a sound plays on the staff page)
waiting     ── a staff member replies ─────────────────────────────────────────► staff     (the AI is not called at all)
waiting     ── nobody within LIVE_CHAT_WAIT_MINUTES (5) ───────────────────────► sorry + the phone number, assistant again
staff       ── "Hand back to the assistant", or LIVE_CHAT_IDLE_MINUTES (10) quiet ► assistant again
```

## 1. The customer (app)

- Under the chat: a **👤 Staff se baat karein** button.
- While waiting: "⏳ Staff ko bula liya hai…". With staff: "👤 Sana aap se baat kar rahe hain".
- Staff messages have their own bubble with the staff member's **first name**. The app checks for new messages every
  4 seconds while a person has the chat.
- The assistant can also call staff by itself (tool `talk_to_staff`) when the customer asks for a human, or when it
  cannot help after one honest try.

## 2. The staff page

| Screen | Who (default) | What |
| --- | --- | --- |
| **Live chats** | cashiers, managers (`chats.reply`) | waiting chats first, with a timer; the chat before the handover; the cart and orders; quick answers; a reply box; **Hand back to the assistant**. It refreshes by itself. |
| **Chat history** | managers (`chats.view`) | past chats (kept `CHAT_SESSION_TTL_HOURS`), search by words, "only chats with staff" |

- A new waiting chat, or a new message in a staff chat, plays a **message sound** (two quick notes) and shows a pop-up.
  The sidebar says "💬 1 customer waiting".
- **Phone numbers are hidden** in both screens (03** *** 4567).
- Every ask, pick-up and hand-back is in the Activity log (`chat.*`).

## 3. After the handover

When the live part ends, what the customer and the staff said is added to the normal chat history (`[Staff Sana] …`). The
assistant knows what was agreed when it answers again.

## 4. Settings (.env)

| Setting | Default | Meaning |
| --- | --- | --- |
| `LIVE_CHAT_ENABLED` | `true` | the button and the tool |
| `LIVE_CHAT_WAIT_MINUTES` | `5` | nobody answers: the assistant says sorry and gives `RESTAURANT_PHONE` |
| `LIVE_CHAT_IDLE_MINUTES` | `10` | no message either way: back to the assistant |
| `RESTAURANT_PHONE` | empty | the number given when nobody answers (set it!) |

## 5. API

- `POST /chat/{sid}/staff` `{"reason"?}` → starts waiting; answers with `live` and every `messages`.
- `GET /chat/{sid}/live` → `{"live": {state, staff_name, asked_at, end_reason, phone}, "messages": [...]}` (poll it).
- Every chat answer carries `live` (null = never asked) and `live_chat` (the button is on).
- While a person has the chat, `POST /chat/{sid}/message` answers `reply.to_staff = true` and the full `messages`.

Tests: `tests/test_live_chat.py`.
