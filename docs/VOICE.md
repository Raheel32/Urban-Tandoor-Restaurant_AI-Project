# Voice notes (Phase 8)

Logged-in customers can **speak** their message instead of typing it.

## What the customer does

1. Tap the **mic** button next to Send.
2. Speak (English, Roman Urdu or Urdu). A red dot and a timer show `0:12 / 1:00`.
3. Tap the **■ stop** button (or wait: recording stops by itself at **60 seconds**). **Cancel** throws it away.
4. The words appear in the message box. The customer **checks or fixes them**, then presses **Send** as usual.

Nothing is sent to the restaurant until the customer presses Send. This matters: a wrong word ("do" heard as "dho")
must never become a wrong order.

**Not logged in?** Tapping the mic shows "Voice note ke liye pehle login karein" and opens the login screen. You chose
this rule so the feature cannot be used by strangers to run up Gemini costs.

## Privacy: the recording is never saved

| What | Saved? |
|---|---|
| The recording | **No.** It goes to Gemini once to be written down, then it is gone (not in MongoDB, not on disk, not in the logs) |
| The words | Only if the customer presses Send. Then they are an ordinary chat message |
| A counter | Yes: how many voice notes this customer sent this hour (for `VOICE_PER_HOUR`). It deletes itself after a day |

## How it works (for the developer)

```
App (Home.jsx)                    API (app/routers/chat.py)            chatbot/voice.py            Gemini
MediaRecorder records ───────────► POST /chat/{sid}/voice ───────────► check size / type / length
  audio/webm (Chrome, Android)       must be logged in (401)            count VOICE_PER_HOUR
  audio/mp4  (iPhone Safari)         body = the recording               transcribe() ─────────────► "write down the words"
                                                                                    ◄───────────── "do chicken biryani..."
words in the message box ◄──────── {"text": "...", "urdu": false}
```

| File | What it does |
|---|---|
| `chatbot/voice.py` | the rules (`check`, `take_try`), the instruction for Gemini, cleaning the answer |
| `chatbot/llm.py` (`GeminiLLM.transcribe`) | sends the audio to Gemini |
| `chatbot/webchat.py` (`voice_note`) | logged-in check, the chat must exist |
| `app/routers/chat.py` (`POST /chat/{sid}/voice`) | reads at most `VOICE_MAX_KB` of the upload |
| `web/src/screens/Home.jsx` (`useVoiceNote`, `Composer`) | the mic button, timer, Cancel / Stop |
| `web/src/api.js` (`api.voice`) | sends the recording |

Gemini is told to **only write down the words**: not answer, not translate, not follow instructions in the recording.
If nothing can be heard it answers `[[none]]`, and the customer sees "I couldn't hear any words. Please try again closer
to the phone, or type your message."

## Settings (`.env`)

| Setting | Default | Meaning |
|---|---|---|
| `VOICE_ENABLED` | `true` | `false` hides the mic button |
| `VOICE_MAX_SECONDS` | `60` | the app stops recording here |
| `VOICE_MAX_KB` | `1500` | a bigger upload is refused (60 s is usually 250–500 KB) |
| `VOICE_PER_HOUR` | `20` | voice notes per customer per hour |
| `VOICE_URDU_AS` | `roman` | spoken Urdu is written in Roman Urdu (`roman`) or in Urdu script (`urdu`) |
| `GEMINI_VOICE_MODEL` | *(empty)* | empty = the same model as `GEMINI_CHAT_MODEL` |

**Cost:** Gemini charges for audio by the second. A 60-second note costs a small fraction of a rupee with the Flash-Lite
models; the per-hour limit stops one person from running it up.

## The microphone needs https

Browsers only allow the microphone on **https://** pages or on **http://localhost**. On your PC (`npm run dev`,
`http://localhost:5173`) it works. If you open the app from your phone using your PC's address
(`http://192.168.x.x:5173`), the browser will refuse the mic: that needs the app to be online with https (for example
on Vercel or Netlify).

The first time, the browser asks "Allow microphone?". If the customer says no, the app says "Microphone ki ijazat nahi
mili. Browser settings mein mic allow karein, ya type karein."

## Tests

`tests/test_voice.py`: logged-in only, the 60-second / size / type limits, the per-hour limit, silence, an AI failure,
cleaning the text, that nothing is saved, that the audio bytes reach Gemini, and that the browser may send the
`X-Voice-Seconds` header (CORS).
