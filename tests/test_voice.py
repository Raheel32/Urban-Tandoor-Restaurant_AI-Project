"""Phase 8 - voice notes (docs/VOICE.md): logged-in customers only, at most 60 seconds, the words come back to check
before sending, and the recording is never saved."""
import pytest

from app import config
from chatbot import voice
from chatbot.llm import LLMError
from tests.test_chat_api import api, llm, new_chat, register  # noqa: F401  (fixtures)

AUDIO = b"\x1aE\xdf\xa3" + b"\x00" * 4000                     # looks like a small WebM file
WEBM = {"Content-Type": "audio/webm;codecs=opus", "X-Voice-Seconds": "4.2"}


@pytest.fixture()
def heard(llm):
    """The scripted AI 'hears' whatever the test puts in heard["text"]."""
    box = {"text": "mujhe do chicken biryani chahiye", "calls": []}

    def transcribe(audio, mime, instruction):
        box["calls"].append({"bytes": len(audio), "mime": mime, "instruction": instruction})
        if isinstance(box["text"], Exception):
            raise box["text"]
        return box["text"]
    llm.transcribe = transcribe
    return box


def logged_in_chat(api):
    headers = register(api)
    return new_chat(api, headers)["sid"], headers


def send(api, sid, headers, audio=AUDIO, extra=None):
    return api.post(f"/chat/{sid}/voice", content=audio, headers={**headers, **WEBM, **(extra or {})})


# ------------------------------------------------------------------ the happy path
def test_a_voice_note_comes_back_as_text_and_nothing_is_saved(api, heard, db):
    sid, headers = logged_in_chat(api)
    before = api.post("/chat/session", json={"sid": sid}, headers=headers).json()["messages"]
    r = send(api, sid, headers)
    assert r.status_code == 200, r.text
    assert r.json() == {"text": "mujhe do chicken biryani chahiye", "urdu": False}
    assert heard["calls"][0]["mime"] == "audio/webm" and heard["calls"][0]["bytes"] == len(AUDIO)
    # nothing went into the chat: the customer checks the words and presses Send themselves
    assert api.post("/chat/session", json={"sid": sid}, headers=headers).json()["messages"] == before
    # the recording is stored nowhere - only a counter
    for name in db.list_collection_names():
        for doc in db[name].find({}):
            assert AUDIO not in [v for v in doc.values() if isinstance(v, bytes)], name
    assert db.chat_limits.count_documents({"_id": {"$regex": "^voice\\|"}}) == 1


def test_quotes_and_extra_spaces_are_cleaned(api, heard):
    sid, headers = logged_in_chat(api)
    heard["text"] = '  "Do   zinger burger,\n aur ek  pepsi"  '
    assert send(api, sid, headers).json()["text"] == "Do zinger burger, aur ek pepsi"


def test_urdu_script_is_flagged(api, heard):
    sid, headers = logged_in_chat(api)
    heard["text"] = "مجھے دو Chicken Biryani چاہیے"
    assert send(api, sid, headers).json() == {"text": "مجھے دو Chicken Biryani چاہیے", "urdu": True}


def test_safari_recordings_work(api, heard):
    sid, headers = logged_in_chat(api)
    assert send(api, sid, headers, extra={"Content-Type": "audio/mp4"}).status_code == 200
    assert heard["calls"][0]["mime"] == "audio/mp4"


# ------------------------------------------------------------------ who may use it
def test_only_logged_in_customers(api, heard):
    sid = new_chat(api)["sid"]
    r = api.post(f"/chat/{sid}/voice", content=AUDIO, headers=WEBM)
    assert r.status_code == 401 and heard["calls"] == []


def test_an_unknown_chat_is_refused(api, heard):
    _, headers = logged_in_chat(api)
    assert send(api, "x" * 22, headers).status_code == 404 and heard["calls"] == []


# ------------------------------------------------------------------ the limits
def test_too_long_too_big_empty_or_not_audio(api, heard):
    sid, headers = logged_in_chat(api)
    assert send(api, sid, headers, extra={"X-Voice-Seconds": "75"}).status_code == 413
    big = b"\x00" * (config.VOICE_MAX_KB * 1024 + 1)
    assert send(api, sid, headers, audio=big).status_code == 413
    assert send(api, sid, headers, audio=b"\x1aE").status_code == 422
    r = send(api, sid, headers, extra={"Content-Type": "application/pdf"})
    assert r.status_code == 415 and "not supported" in r.json()["detail"]
    assert heard["calls"] == []


def test_per_hour_limit(api, heard, monkeypatch):
    monkeypatch.setattr(config, "VOICE_PER_HOUR", 2)
    sid, headers = logged_in_chat(api)
    assert send(api, sid, headers).status_code == 200
    assert send(api, sid, headers).status_code == 200
    r = send(api, sid, headers)
    assert r.status_code == 429 and "voice notes this hour" in r.json()["detail"]
    other = register(api, phone="0321 7654321", name="Sara")                    # the limit is per customer
    assert send(api, new_chat(api, other)["sid"], other).status_code == 200


def test_switched_off(api, heard, monkeypatch):
    monkeypatch.setattr(config, "VOICE_ENABLED", False)
    sid, headers = logged_in_chat(api)
    assert send(api, sid, headers).status_code == 404
    assert api.get("/chat/settings").json()["voice"]["enabled"] is False


def test_settings_tell_the_app_the_rules(api):
    assert api.get("/chat/settings").json()["voice"] == {"enabled": True, "max_seconds": 60, "max_kb": 1500,
                                                         "logged_in_only": True}


# ------------------------------------------------------------------ when nothing is heard / the AI fails
def test_silence_is_a_polite_try_again(api, heard):
    sid, headers = logged_in_chat(api)
    heard["text"] = voice.NOTHING
    r = send(api, sid, headers)
    assert r.status_code == 422 and "couldn't hear" in r.json()["detail"]


def test_ai_failure_says_type_instead(api, heard):
    sid, headers = logged_in_chat(api)
    heard["text"] = LLMError("The assistant is very busy right now. Please type your message instead.")
    r = send(api, sid, headers)
    assert r.status_code == 503 and "type your message" in r.json()["detail"]


def test_long_speech_is_cut_to_the_message_limit(api, heard):
    sid, headers = logged_in_chat(api)
    heard["text"] = "biryani " * 200
    assert len(send(api, sid, headers).json()["text"]) == config.CHAT_MAX_INPUT_CHARS


# ------------------------------------------------------------------ what Gemini is asked
def test_the_instruction_only_asks_for_the_words(monkeypatch):
    text = voice.instruction()
    assert "Do NOT answer" in text and voice.NOTHING in text and "Roman Urdu" in text
    monkeypatch.setattr(config, "VOICE_URDU_AS", "urdu")
    assert "Urdu script" in voice.instruction()


def test_gemini_gets_the_audio_bytes(monkeypatch):
    from chatbot.llm import GeminiLLM

    class Models:
        def generate_content(self, model, contents, config):
            self.model, self.contents = model, contents
            return type("R", (), {"text": " Do biryani "})()

    class Client:
        models = Models()
    g = GeminiLLM(client=Client())
    assert g.transcribe(AUDIO, "audio/webm", "write it down") == "Do biryani"
    part = Client.models.contents[0].parts[0]
    assert part.inline_data.data == AUDIO and part.inline_data.mime_type == "audio/webm"
    assert Client.models.model == config.GEMINI_VOICE_MODEL


def test_the_app_may_send_the_voice_header(api):
    """The app runs on another address (port 5173): the browser asks first (CORS) whether X-Voice-Seconds is allowed."""
    r = api.options("/chat/abc/voice", headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "POST",
                                                "Access-Control-Request-Headers": "authorization,content-type,x-voice-seconds"})
    assert r.status_code == 200 and "x-voice-seconds" in r.headers["access-control-allow-headers"].lower()
