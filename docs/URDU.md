# Chatting in Urdu script (Phase 7)

Customers can now type in **Urdu script** (اردو), not only English and Roman Urdu.

## What the customer sees

| They type | The bot answers |
|---|---|
| `chicken biryani kitne ki hai?` (Roman Urdu) | Roman Urdu, as before |
| `چکن بریانی کتنے کی ہے؟` (Urdu script) | Urdu script: `Chicken Biryani کی قیمت Rs 420 ہے۔` |

- **Dish names, prices and numbers stay in English letters.** The kitchen, the receipt and the menu all use the English names, so a customer can match what the bot says with what they see on the menu.
- Urdu messages are shown **right to left** in the **Noto Nastaliq Urdu** font (the usual newspaper style of Urdu writing). English messages are not changed.
- The answer buttons switch to Urdu too: `Haan, place karo` becomes `ہاں، آرڈر کر دیں`, `Nahi shukriya` becomes `نہیں، شکریہ`, and so on. Branch names and dish names on buttons stay in English.
- The message box sets its direction by itself (`dir="auto"`): it turns right to left as soon as the customer starts typing in Urdu.

## How it works (for the developer)

| Piece | File | What it does |
|---|---|---|
| Language rule | `chatbot/agent.py` (LANGUAGE) | tells Gemini: Urdu script in, Urdu script out; dish names, prices and numbers in English letters |
| Booking guard | `chatbot/booking_guard.py` | understands Urdu words for numbers (`چار`, `آٹھ`), days (`آج`, `کل`, `پرسوں`, `جمعرات`), `بجے`, `گھنٹہ`, `ڈیڑھ`, and Urdu digits (`۸` = 8) |
| Buttons | `chatbot/suggest.py` (`URDU_LABELS`, `is_urdu`, `in_urdu`) | if the customer's last message is in Urdu script, the button labels are swapped for Urdu ones |
| API | `chatbot/webchat.py` (`suggestions`) | the reply carries `"urdu": true` when the chat is in Urdu script |
| App | `web/src/screens/Home.jsx` (`rtl()`), `web/src/styles.css`, `web/src/main.jsx` | right-to-left bubbles, the Nastaliq font |

**Why the booking guard matters:** the bot is not allowed to book a table with a day, time or number of guests the customer never said (the "booking guard" in `chatbot/booking_guard.py`). Before Phase 7 the guard only knew English and Roman Urdu words, so an Urdu-script booking like `کل رات آٹھ بجے چار لوگ` would have been refused as "not said". Now it is understood:

```
کل        -> tomorrow
آٹھ بجے    -> 8 o'clock (20:00 in the evening)
چار لوگ    -> 4 guests
ڈیڑھ گھنٹہ -> 90 minutes
```

A message is treated as Urdu when it has **at least 3 Urdu letters**. A single Urdu word inside an English sentence does not switch the buttons.

## Adding more Urdu button labels

Open `chatbot/suggest.py` and add a line to `URDU_LABELS`:

```python
URDU_LABELS = {"Haan, place karo": "ہاں، آرڈر کر دیں",
               ...
               "Your new button": "آپ کا نیا بٹن"}
```

The left side must be exactly the English/Roman label the button already has.

## The font

The font file comes with the app (`@fontsource/noto-nastaliq-urdu`), so it works offline and needs no Google Fonts call. After pulling this change, run once:

```powershell
cd web
npm install
```

The browser downloads the font only when Urdu text appears on screen, so English-only customers do not pay for it.

## Tests

- `tests/test_urdu.py`: the booking guard with Urdu sentences and digits, the Urdu buttons, the `urdu` flag in the API.
- `evals/cases/customer.yaml`: `urdu-script-price` and `urdu-script-booking` (real Gemini conversations; see `docs/EVALS.md`).
