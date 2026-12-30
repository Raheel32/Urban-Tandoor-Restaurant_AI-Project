// HOME = the Welcome screen until the customer writes something, then the chat (same screen, same message box).
import { Fragment, useEffect, useRef, useState } from "react";
import { api, rs } from "../api.js";
import { useApp } from "../state.jsx";
import { AddOrStep, CartBar, Header, QuickReplies, realSize, Thumb } from "../components/ui.jsx";
import { DishStars, RatingQuestion } from "../components/Rating.jsx";
import Banners from "../components/Banners.jsx";
import { Marks } from "../components/ui.jsx";
import { Stamps } from "../components/StampCard.jsx";
import { Go } from "../components/Icons.jsx";
import { Again, CategoryIcon, Clock, Mic, Retry, Send, Square, Stop, Wifi } from "../components/Icons.jsx";

export default function Home() {
  const app = useApp();
  const talking = app.messages.length > 1 || app.sending;     // the first message is the greeting
  return (
    <div className="screen">
      <Header />
      {talking ? <Chat /> : <Welcome />}
      <CartBar />
      <Composer />
    </div>
  );
}

// ---------------------------------------------------------------- Welcome
function Welcome() {
  const app = useApp();
  const [menu, setMenu] = useState(null);
  const branchId = app.cart.branch?.id || null;
  useEffect(() => {
    let alive = true;
    app.menuFor(branchId).then((m) => alive && setMenu(m)).catch(() => {});
    return () => { alive = false; };
  }, [branchId, app.menuFor]);       // eslint-disable-line react-hooks/exhaustive-deps

  const first = (app.me?.name || app.account?.name || "").split(" ")[0];
  const last = app.me?.orders?.[0];
  const sections = menu?.sections || [];
  const drinks = sections.find((s) => /bever|drink/i.test(s.category));
  const tiles = [...sections.filter((s) => s !== drinks).slice(0, 4), drinks].filter(Boolean).map((s) => s.category);
  const items = Object.fromEntries(sections.flatMap((s) => s.items).map((i) => [i.menu_id, i]));
  const popular = (menu?.popular || []).map((id) => items[id]).filter(Boolean).slice(0, 3);

  const rules = app.settings?.loyalty, mine = app.me?.loyalty;
  const stampsOn = rules?.enabled && rules.bonus_every > 0 && rules.bonus_points > 0;

  return (
    <main className="scroll">
      {app.chatExpired && <p className="muted" style={{ margin: 0, fontSize: 13 }}>Purani chat {app.settings?.chat_ttl_hours || 24} ghante baad khatam ho gayi thi, yeh nayi chat hai.</p>}
      <div className="hello">
        <h1>{first ? `Salam ${first}, bhook lagi hai?` : "Salam! Bhook lagi hai?"}</h1>
        <p>Menu dekhiye, order kijiye ya table book kijiye. English ya Roman Urdu, dono chalega.</p>
      </div>

      <RatingQuestion />
      <Banners branchId={branchId} />

      {!branchId && (
        <section className="stack" aria-label="Choose a branch">
          <div className="label">Kis branch se order karenge?</div>
          <div className="chips">
            {app.branches.map((b) => (
              <button key={b.id} className="chip" onClick={() => app.setBranch(b.id)} disabled={app.busy}
                      title={b.status_text}>{b.name}{b.open === false ? " · band" : ""}</button>
            ))}
          </div>
        </section>
      )}

      {last && (
        <div className="again">
          <span style={{ color: "var(--red)" }}><Again /></span>
          <div className="text">
            <strong>Pichla order</strong><br />
            <span className="muted">{last.items.slice(0, 2).join(", ")}{last.items.length > 2 ? "…" : ""} · {rs(last.total_pkr)}</span>
          </div>
          <button className="btn small" onClick={() => app.reorder(last.order_no)} disabled={app.busy}>Dobara</button>
        </div>
      )}

      <div className="tiles">
        {tiles.map((c) => (
          <button key={c} className="tile" onClick={() => app.go(`/menu/${c}`)}><CategoryIcon name={c} />{c}</button>
        ))}
        {app.settings?.reservations_enabled && (
          <button className="tile" onClick={() => app.go("/book")}><CategoryIcon name="Book table" />Book table</button>
        )}
      </div>
      {stampsOn && (
        <button type="button" className="stamp-card slim" onClick={() => app.go(app.account ? "/card" : "/login/card/new")}>
          <span className="stamp-head"><strong>{mine ? "Mera stamp card" : "Stamp card banayein"}</strong><Go /></span>
          <Stamps have={mine?.stamps || 0} every={rules.bonus_every} />
          <span>{mine ? `${mine.orders_to_bonus} aur, phir Rs. ${rules.bonus_points} ke points` : `Har ${rules.bonus_every} orders par Rs. ${rules.bonus_points} ke points`}</span>
        </button>
      )}
      {app.liveChat && <LiveBar />}

      {popular.length > 0 && (
        <section>
          <div className="section-head">
            <h2>Popular right now</h2>
            <a href="#/menu">Full menu</a>
          </div>
          {popular.map((item) => (
            <div className="dish-row" key={item.menu_id}>
              <Thumb src={item.image} alt={item.name} />
              <div className="info">
                <div className="dish-name">{item.name}</div>
                <div className="muted">{rs(item.price_pkr)}{item.note ? ` · ${item.note}` : ""}</div>
                <Marks item={item} />
                <DishStars rating={item.rating} />
              </div>
              <AddOrStep item={item} pending={(menu.branch || null) !== branchId} />
            </div>
          ))}
        </section>
      )}
      <InstallHint />
    </main>
  );
}

// "Add to home screen": browsers that support it send an event we can keep and use later.
let installEvent = null;
window.addEventListener("beforeinstallprompt", (e) => { e.preventDefault(); installEvent = e; });
function InstallHint() {
  const [shown, setShown] = useState(!!installEvent);
  if (!shown) return null;
  return (
    <div className="note" style={{ display: "flex", alignItems: "center", gap: 12 }}>
      <span style={{ flex: 1 }}><strong>App install karein</strong><br />Agli baar ek tap mein order.</span>
      <button className="btn small" onClick={async () => { installEvent?.prompt(); installEvent = null; setShown(false); }}>Install</button>
    </div>
  );
}

// ---------------------------------------------------------------- the chat
function Chat() {
  const app = useApp();
  const end = useRef(null);
  useEffect(() => { end.current?.scrollIntoView({ behavior: "smooth", block: "end" }); },
            [app.messages.length, app.sending, app.suggestions]);
  const lastBot = app.messages.map((m) => m.role).lastIndexOf("assistant");
  const { upsell, quick_replies: replies } = app.suggestions;
  const withStaff = ["waiting", "staff"].includes(app.live?.state);     // a person has the chat: no bot buttons
  return (
    <main className="scroll chat" aria-live="polite">
      <div className="when">Aaj</div>
      {app.messages.map((m, i) => (
        <Fragment key={i}>
          <Message m={m} />
          {i === lastBot && !app.sending && !withStaff && upsell && <Upsell offer={upsell} />}
          {i === lastBot && !app.sending && !withStaff && <QuickReplies replies={replies} />}
        </Fragment>
      ))}
      {app.sending && <div className="typing" aria-label="The assistant is typing"><span /><span /><span /></div>}
      <RatingQuestion />
      <LiveBar />
      <div ref={end} style={{ height: 1 }} />
    </main>
  );
}

// Talk to a real person: a small bar under the chat (docs/LIVE_CHAT.md)
function LiveBar() {
  const app = useApp();
  if (!app.liveChat) return null;
  const st = app.live?.state;
  if (st === "waiting") return <div className="live-bar waiting" role="status">⏳ Staff ko bula liya hai, jawab yahin aaye ga…</div>;
  if (st === "staff") return <div className="live-bar on" role="status">👤 {app.live.staff_name || "Staff"} aap se baat kar rahe hain</div>;
  return (
    <div className="live-bar">
      <button type="button" className="chip" onClick={() => app.talkToStaff()} disabled={app.busy || app.sending}>
        👤 Staff se baat karein
      </button>
    </div>
  );
}

// The AI writes plain text with an occasional **bold**: show that safely (React escapes everything else).
// Only **word** counts as bold: the stars in a masked phone number ("+92 3** *** 4567") must stay as they are.
// The masked number is set aside first (even when the AI writes it in bold), then put back unchanged.
const BOLD = /(\*\*[^*\s](?:[^*]*[^*\s])?\*\*)/g;
const MASKED = /\+92 3\*\* \*\*\* \d{4}/g;
// Urdu script reads right to left, in a Nastaliq font (docs/URDU.md)
const URDU = /[\u0600-\u06ff]/g;
function rtl(text) {
  return (String(text || "").match(URDU) || []).length >= 3 ? { dir: "rtl", lang: "ur", "data-urdu": "" } : {};
}

function Rich({ text }) {
  const kept = [];
  const safe = String(text || "").replace(MASKED, (m) => { kept.push(m); return `\u0000${kept.length - 1}\u0000`; });
  const back = (s) => s.replace(/\u0000(\d+)\u0000/g, (_, n) => kept[Number(n)]);
  return safe.split(BOLD).map((part, i) =>
    i % 2 === 1 ? <strong key={i}>{back(part.slice(2, -2))}</strong> : <Fragment key={i}>{back(part)}</Fragment>);
}

const STATES = {
  limit: { icon: <Stop />, title: "Bohat zyada messages" },
  offline: { icon: <Wifi />, title: "Connection nahi hai" },
  error: { icon: <Retry />, title: "Assistant abhi bohat busy hai" },
};

function Message({ m }) {
  const app = useApp();
  if (m.role === "user") return <div className="msg user" {...rtl(m.text)}>{m.text}</div>;
  if (m.role === "staff") {
    return <div className="msg bot staff" {...rtl(m.text)}><span className="who">👤 {m.name || "Staff"} · Urban Tandoor</span>{m.text}</div>;
  }
  if (m.state || m.error) {
    const st = STATES[m.state || "error"];
    return (
      <div className={`msg state ${m.state || "error"}`} role="alert">
        <span className="ic">{st.icon}</span>
        <div>
          <strong>{st.title}</strong><br />
          <span className="muted" style={{ fontSize: 14 }}>{m.text}</span>
          {m.state !== "limit" && <div className="muted" style={{ marginTop: 6 }}>Aap ka cart mehfooz hai.</div>}
        </div>
      </div>
    );
  }
  return (
    <>
      <div className="msg bot" {...rtl(m.text)}><Rich text={m.text} /></div>
      {m.card?.kind === "menu" && <MenuCard category={m.card.category} />}
      {m.card?.kind === "review" && <ReviewCard card={m.card} />}
      {m.card?.kind === "order" && <OrderCard card={m.card} onTrack={() => app.go(`/order/${m.card.order_no}`)} />}
    </>
  );
}

function MenuCard({ category }) {
  const app = useApp();
  const [menu, setMenu] = useState(null);
  const branchId = app.cart.branch?.id || null;
  useEffect(() => {
    app.menuFor(branchId).then(setMenu).catch(() => {});
  }, [branchId, app.menuFor]);       // eslint-disable-line react-hooks/exhaustive-deps
  if (!menu) return null;
  const section = menu.sections.find((s) => s.category === category);
  if (!section) {
    return <button className="btn outline" onClick={() => app.go("/menu")}>Poora menu dekhein</button>;
  }
  const items = section.items.filter((i) => ["AVAILABLE", "LOW", "NO_RECIPE"].includes(i.status));
  return (
    <div className="card">
      <div className="card-title">{section.category}</div>
      {items.slice(0, 5).map((item) => (
        <div className="card-row" key={item.menu_id}>
          <Thumb src={item.image} alt={item.name} small />
          <div style={{ flex: 1, minWidth: 0 }}>
            <div className="dish-name">{item.name}</div>
            <div className="muted">{rs(item.price_pkr)}{item.note ? ` · ${item.note}` : ""}</div>
          </div>
          <AddOrStep item={item} pending={(menu.branch || null) !== branchId} />
        </div>
      ))}
      {items.length > 5 && (
        <button className="btn ghost" onClick={() => app.go(`/menu/${section.category}`)}>Sab {items.length} dekhein</button>
      )}
    </div>
  );
}

function ReviewCard({ card }) {
  return (
    <div className="card">
      <div className="card-title">Order summary · {card.order_type}</div>
      {card.lines.map((ln, i) => (
        <div className="card-row" key={i}>
          <Thumb src={ln.image} alt={ln.item} small />
          <div style={{ flex: 1 }}>
            <div className="dish-name">{ln.qty} × {ln.item}</div>
            {(realSize(ln.size) || ln.add_ons?.length > 0) && <div className="muted">{[realSize(ln.size), ...(ln.add_ons || [])].filter(Boolean).join(" · ")}</div>}
            {ln.includes && <div className="muted">{ln.includes.join(" + ")}</div>}
          </div>
          <strong>{rs(ln.line_total_pkr)}</strong>
        </div>
      ))}
      {card.delivery_fee_pkr ? <div className="card-row line-sum"><span>Delivery</span><span>{rs(card.delivery_fee_pkr)}</span></div> : null}
      {card.promo ? <div className="card-row line-sum"><span>🏷️ Code {card.promo.code}</span><span>−{rs(card.promo.discount_pkr)}</span></div> : null}
      {card.points_used ? <div className="card-row line-sum"><span>🎁 Points</span><span>−{rs(card.points_used)}</span></div> : null}
      <div className="card-foot"><span>Total</span><span>{rs(card.total_pkr ?? card.subtotal_pkr)}</span></div>
    </div>
  );
}

export function OrderCard({ card, onTrack }) {
  const o = card.order;
  return (
    <div className="card">
      <div className="card-row">
        <div style={{ flex: 1 }}>
          <div className="muted">Order {card.order_no}</div>
          <div className="dish-name">{o ? o.status_text : "Order placed"}</div>
          {o && <div className="muted">{o.items.length} {o.items.length === 1 ? "item" : "items"} · {rs(o.total_pkr)}</div>}
        </div>
        <button className="btn small" onClick={onTrack}>Track</button>
      </div>
    </div>
  );
}

function Upsell({ offer }) {
  const app = useApp();
  return (
    <div className="upsell">
      <Thumb src={offer.image} alt={offer.name} small />
      <div className="text"><strong>{offer.text}</strong><br /><span className="muted">{offer.name} · {rs(offer.price_pkr)}</span></div>
      <button className="add-btn" onClick={() => app.add(offer.menu_id)} disabled={app.busy} aria-label={`Add ${offer.name}`}>+</button>
    </div>
  );
}

// ---------------------------------------------------------------- voice notes (docs/VOICE.md)
// Tap the mic, speak (up to 60 s), tap again: the words appear in the message box to check, then Send as usual.
// Only for logged-in customers. The microphone works on https:// or http://localhost only (a browser rule).
const canRecord = () => typeof window !== "undefined" && !!window.MediaRecorder && !!navigator.mediaDevices?.getUserMedia;
const AUDIO_TYPES = ["audio/webm;codecs=opus", "audio/webm", "audio/ogg;codecs=opus", "audio/mp4"];

function useVoiceNote(maxSeconds, onText) {
  const app = useApp();
  const [state, setState] = useState("idle");          // idle | recording | listening (Gemini is writing it down)
  const [seconds, setSeconds] = useState(0);
  const rec = useRef(null);

  const stopStream = () => rec.current?.stream.getTracks().forEach((t) => t.stop());
  useEffect(() => () => { stopStream(); clearInterval(rec.current?.timer); }, []);

  const start = async () => {
    let stream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    } catch {
      app.toast("Microphone ki ijazat nahi mili. Browser settings mein mic allow karein, ya type karein.", "error");
      return;
    }
    const type = AUDIO_TYPES.find((t) => window.MediaRecorder.isTypeSupported?.(t));
    const recorder = new window.MediaRecorder(stream, type ? { mimeType: type, audioBitsPerSecond: 32000 } : undefined);
    const chunks = [];
    const began = Date.now();
    rec.current = { recorder, stream, chunks, began, cancelled: false };
    recorder.ondataavailable = (e) => e.data.size && chunks.push(e.data);
    recorder.onstop = async () => {
      clearInterval(rec.current.timer);
      stopStream();
      const took = (Date.now() - began) / 1000;
      if (rec.current.cancelled) { setState("idle"); return; }
      if (took < 0.8) { setState("idle"); app.toast("Mic dabayein, bolein, phir dobara dabayein."); return; }
      setState("listening");
      try {
        const blob = new Blob(chunks, { type: (recorder.mimeType || type || "audio/webm").split(";")[0] });
        const out = await api.voice(app.sid, blob, Math.min(took, maxSeconds));
        onText(out.text);
      } catch (e) {
        app.toast(e.message, "error");
      }
      setState("idle");
    };
    recorder.start(1000);
    setSeconds(0);
    setState("recording");
    rec.current.timer = setInterval(() => {
      const s = Math.floor((Date.now() - began) / 1000);
      setSeconds(s);
      if (s >= maxSeconds && recorder.state === "recording") recorder.stop();   // the 60-second limit
    }, 250);
  };
  const stop = () => rec.current?.recorder.state === "recording" && rec.current.recorder.stop();
  const cancel = () => { if (rec.current) rec.current.cancelled = true; stop(); };
  return { state, seconds, start, stop, cancel };
}

const clock = (s) => `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;

// ---------------------------------------------------------------- the message box
function Composer() {
  const app = useApp();
  const [text, setText] = useState("");
  const input = useRef(null);
  const max = app.settings?.max_message_chars || 500;
  const out = app.messagesLeft === 0;
  const voiceRules = app.settings?.voice;
  const maxSeconds = voiceRules?.max_seconds || 60;
  const voice = useVoiceNote(maxSeconds, (words) => {
    setText((old) => (old.trim() ? `${old.trim()} ${words}` : words).slice(0, max));
    setTimeout(() => input.current?.focus(), 50);
  });
  const showMic = voiceRules?.enabled && canRecord() && !out;
  useEffect(() => {                                   // words sent by the website's "Book a table" button etc.
    if (!app.draft) return;
    setText(app.draft.text.slice(0, max));
    setTimeout(() => input.current?.focus(), 50);
  }, [app.draft]); // eslint-disable-line react-hooks/exhaustive-deps
  const submit = (e) => {
    e.preventDefault();
    if (!text.trim() || app.sending || out) return;
    app.send(text.slice(0, max));
    setText("");
  };
  const mic = () => {
    if (!app.account) {
      app.toast("Voice note ke liye pehle login karein.", "warn");
      app.go("/login");
      return;
    }
    voice.start();
  };
  if (voice.state === "recording") {
    return (
      <div className="composer recording" role="group" aria-label="Recording a voice note">
        <button type="button" className="rec-cancel" onClick={voice.cancel}>Cancel</button>
        <div className="rec-time" aria-live="polite"><span className="rec-dot" /> {clock(voice.seconds)} / {clock(maxSeconds)}</div>
        <button type="button" className="send" aria-label="Stop recording" onClick={voice.stop}><Square /></button>
      </div>
    );
  }
  const listening = voice.state === "listening";
  return (
    <form className="composer" onSubmit={submit}>
      <label htmlFor="msg" className="sr-only">Message</label>
      <input id="msg" ref={input} dir="auto" value={text} onChange={(e) => setText(e.target.value)} maxLength={max} autoComplete="off"
             placeholder={out ? "Is chat ke messages khatam" : listening ? "Sun rahe hain…" : "Apna message likhein…"}
             disabled={out || listening} enterKeyHint="send" />
      {showMic && (
        <button type="button" className="mic" aria-label="Voice note" title={app.account ? "Voice note" : "Voice note (login needed)"}
                onClick={mic} disabled={listening || app.sending}>
          {listening ? <Clock /> : <Mic />}
        </button>
      )}
      <button className="send" aria-label="Send" disabled={!text.trim() || app.sending || out || listening}>
        {app.sending ? <Clock /> : <Send />}
      </button>
    </form>
  );
}
