"""Phase 7 - chatting in Urdu script (docs/URDU.md).
The booking guard understands Urdu words and digits, the AI is told to answer Urdu script in Urdu script
(dish names stay in English), and the answer buttons switch to Urdu labels."""
from datetime import datetime

import pytest

from chatbot import suggest
from chatbot.agent import SYSTEM_PROMPT
from chatbot.booking_guard import unsaid
from tests.test_chat_api import api, chat_with_biryani, llm, new_chat  # noqa: F401  (fixtures)
from tests.test_chatbot_agent import say

NOW = datetime(2026, 12, 13, 4, 22)                         # Sunday 13 Dec 2026


# ------------------------------------------------------------------ the booking guard reads Urdu script
@pytest.mark.parametrize("said, details, missing", [
    ("کل رات آٹھ بجے چار لوگوں کے لیے", {"date": "2026-12-14", "time": "20:00", "party_size": 4}, []),
    ("کل ۸ بجے ۴ لوگ", {"date": "2026-12-14", "time": "20:00", "party_size": 4}, []),          # Urdu digits
    ("آج سات بجے ہم دونوں", {"date": "2026-12-13", "time": "19:00", "party_size": 2}, []),
    ("پرسوں نو بجے پانچ افراد", {"date": "2026-12-15", "time": "21:00", "party_size": 5}, []),
    ("پیر کو دو بجے، چھ لوگ، ڈیڑھ گھنٹہ", {"date": "2026-12-14", "time": "14:00", "party_size": 6,
                                          "stay_minutes": 90}, []),
    ("کل آٹھ بجے چار لوگ، دو گھنٹے", {"date": "2026-12-14", "time": "20:00", "party_size": 4,
                                       "stay_minutes": 120}, []),
    # what the guest did NOT say is still caught
    ("ٹیبل بک کر دو", {"date": "2026-12-13", "time": "20:00", "party_size": 2}, ["date", "time", "party_size"]),
    ("کل آٹھ بجے چار لوگ", {"date": "2026-12-15", "time": "20:00", "party_size": 4}, ["date"]),   # کل != پرسوں
    ("جمعہ کو آٹھ بجے", {"date": "2026-12-17", "time": "20:00"}, ["date"]),                     # Friday != Thursday
])
def test_the_booking_guard_reads_urdu_script(said, details, missing):
    assert unsaid(said, now=NOW, **details) == missing


# ------------------------------------------------------------------ the AI's language rule
def test_the_prompt_tells_the_ai_to_answer_urdu_script_in_urdu_script():
    assert "Urdu script" in SYSTEM_PROMPT and "English letters" in SYSTEM_PROMPT


# ------------------------------------------------------------------ answer buttons
def test_is_urdu_needs_a_few_urdu_letters():
    assert suggest.is_urdu("چکن بریانی کتنے کی ہے؟")
    assert not suggest.is_urdu("chicken biryani kitne ki hai?") and not suggest.is_urdu("") and not suggest.is_urdu(None)


def test_buttons_get_urdu_labels_and_send_urdu_words():
    replies = [{"label": "Haan, place karo", "action": "send", "value": "Haan, place karo"},
               {"label": "Nahi shukriya", "action": "dismiss"},
               {"label": "PECHS", "action": "branch", "value": "PECHS"}]
    out = suggest.in_urdu(replies)
    assert out[0] == {"label": "ہاں، آرڈر کر دیں", "action": "send", "value": "ہاں، آرڈر کر دیں"}
    assert out[1] == {"label": "نہیں، شکریہ", "action": "dismiss"}                 # a dismiss sends nothing
    assert out[2] == replies[2]                                                     # branch names stay


def test_an_urdu_message_gets_urdu_buttons_and_the_urdu_flag(api, llm):
    sid, _ = chat_with_biryani(api)
    llm.script.append(say("Chicken Biryani آپ کی ٹوکری میں ہے۔"))
    out = api.post(f"/chat/{sid}/message", json={"text": "میری ٹوکری میں کیا ہے؟"}).json()
    assert out["suggestions"]["urdu"] is True
    labels = [q["label"] for q in out["suggestions"]["quick_replies"]]
    assert labels and any(suggest.is_urdu(x) for x in labels)
    assert "Nahi shukriya" not in labels and "Checkout" not in labels


def test_roman_urdu_keeps_the_usual_buttons(api, llm):
    sid, _ = chat_with_biryani(api)
    llm.script.append(say("Chicken Biryani aap ki tokri mein hai."))
    out = api.post(f"/chat/{sid}/message", json={"text": "meri tokri mein kya hai?"}).json()
    assert out["suggestions"]["urdu"] is False
    assert not any(suggest.is_urdu(q["label"]) for q in out["suggestions"]["quick_replies"])
