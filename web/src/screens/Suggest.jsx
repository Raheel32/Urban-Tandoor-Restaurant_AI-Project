// THE SUGGESTION BOX (#/suggest/<code of the stand>): no login, no name (docs/HUB.md).
import { useState } from "react";
import { api } from "../api.js";
import { useApp } from "../state.jsx";
import { TitleBar } from "../components/ui.jsx";

const MAX = 600;

export default function Suggest() {
  const app = useApp();
  const [text, setText] = useState("");
  const [phone, setPhone] = useState("");
  const [answer, setAnswer] = useState(false);
  const [error, setError] = useState(null);
  const [working, setWorking] = useState(false);
  const [sent, setSent] = useState(false);

  const submit = async (e) => {
    e.preventDefault();
    setError(null);
    setWorking(true);
    try {
      await api.suggest(text, answer ? phone : null, app.route.param);
      setSent(true);
    } catch (err) {
      setError(err.message);
    } finally {
      setWorking(false);
    }
  };

  if (sent) {
    return (
      <div className="screen">
        <TitleBar title="Suggestion box" back="/hub" />
        <div className="center" role="status">
          <h1 style={{ margin: 0, fontSize: 26 }}>Shukriya!</h1>
          <p className="muted" style={{ margin: 0 }}>Aap ki baat restaurant tak pohanch gayi.</p>
          <button className="btn" style={{ maxWidth: 260 }} onClick={() => app.go(`/hub${app.route.param ? `/${app.route.param}` : ""}`)}>Theek hai</button>
        </div>
      </div>
    );
  }
  return (
    <div className="screen">
      <TitleBar title="Suggestion box" back="/hub" />
      <main className="scroll">
        <p className="muted" style={{ margin: 0 }}>Kya acha laga, kya behtar ho sakta hai? Hum aap ka naam nahi poochte aur nahi rakhte.</p>
        <form className="stack" onSubmit={submit}>
          <label className="field">Aap ki baat
            <textarea className="textarea" dir="auto" rows={6} required minLength={5} maxLength={MAX} value={text} onChange={(e) => setText(e.target.value)}
                      placeholder="English, Roman Urdu ya اردو" />
            <span className="hint">{text.length} / {MAX}</span>
          </label>
          <label className="check"><input type="checkbox" checked={answer} onChange={(e) => setAnswer(e.target.checked)} />Mujhe jawab chahiye (number likhna hoga)</label>
          {answer && (
            <label className="field">Phone number
              <input className="input" type="tel" inputMode="tel" autoComplete="tel" required placeholder="0300 1234567" value={phone} onChange={(e) => setPhone(e.target.value)} />
              <span className="hint">Sirf jawab dene ke liye.</span>
            </label>
          )}
          {error && <div className="alert" role="alert">{error}</div>}
          <button className="btn" disabled={working || text.trim().length < 5}>{working ? "Ek second…" : "Bhejein"}</button>
        </form>
        <p className="muted" style={{ fontSize: 13, margin: 0 }}>Kisi order mein masla hai? Us order ke page par "Masla report karein" dabayein, wahan staff foran dekhta hai.</p>
      </main>
    </div>
  );
}
