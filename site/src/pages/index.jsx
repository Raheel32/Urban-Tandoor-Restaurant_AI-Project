// HOME: the headline with an example chat (its box really opens the chat), popular dishes, how ordering works, what the
// assistant can do, and one last "order now".
import { useState } from "react";
import { mount } from "../start.jsx";
import { api, useData } from "../api.js";
import { APP_URL } from "../config.js";
import { home } from "../content.js";
import { Band, BookButton, ChatLink, DishCard, Eyebrow, Icon, Loading, ORDERABLE, OrderButton, Page, photoOf } from "../ui.jsx";

// Type here and press the arrow: the real chat opens with your words in its message box.
function ChatStart() {
  const [text, setText] = useState("");
  const start = (e) => {
    e.preventDefault();
    if (window.UrbanTandoor) window.UrbanTandoor.open({ path: "/", prefill: text.trim() });
    else window.open(`${APP_URL}/#/`, "_blank", "noopener");
    setText("");
  };
  return (
    <form className="chat-form" onSubmit={start}>
      <label className="sr-only" htmlFor="say">Your order</label>
      <input id="say" value={text} onChange={(e) => setText(e.target.value)} maxLength={200} autoComplete="off"
             placeholder="Type your order in English or Roman Urdu…" />
      <button className="round" type="submit" aria-label="Open the chat with this message"><Icon.up /></button>
    </form>
  );
}

function Hero() {
  const { before, em, after } = home.title;
  return (
    <section className="hero">
      <div className="wrap hero-grid">
        <div>
          <Eyebrow>{home.eyebrow}</Eyebrow>
          <h1>{before}<em>{em}</em>{after}</h1>
          <p className="lead">{home.intro}</p>
          <div className="hero-actions">
            <ChatLink path="/" className="btn btn-red"><Icon.chat />Start an order</ChatLink>
            <BookButton />
          </div>
          <p className="try">Try asking in English, Roman Urdu or اردو:</p>
          <div className="chips">
            {home.prompts.map((p) => <ChatLink key={p} path="/" say={p} className="chip">“{p}”</ChatLink>)}
          </div>
        </div>
        <div className="hero-chat">
          <div className="chat-head">
            <span className="logo-mark"><Icon.chat size={18} /></span>
            <div><strong>Urban Tandoor Assistant</strong><span className="small">English · Roman Urdu · اردو · Voice notes</span></div>
            <span className="pill">Example</span>
          </div>
          <div className="chat-body" role="img" aria-label="An example of ordering in the chat">
            {home.chat.map((m) => <p key={m.text} className={`msg ${m.who}`}>{m.text}</p>)}
            <div className="preview"><div><span className="small">{home.preview.label}</span><strong>{home.preview.text}</strong></div></div>
          </div>
          <ChatStart />
        </div>
      </div>
    </section>
  );
}

// Four dishes you can order now: the most ordered ones, those with our own photo first.
function Popular() {
  const { data, slow, error } = useData(() => api.menu());
  if (error) return null;                                // the rest of the page still works
  let picks = [];
  if (data) {
    const all = data.sections.flatMap((s) => s.items.map((dish) => ({ dish, category: s.category })))
      .filter((p) => ORDERABLE.has(p.dish.status));
    const rank = (p) => { const i = (data.popular || []).indexOf(p.dish.menu_id); return (photoOf(p.dish.name) ? 0 : 1000) + (i < 0 ? 500 : i); };
    picks = all.map((p, i) => ({ ...p, order: rank(p) + i / 1000 })).sort((a, b) => a.order - b.order).slice(0, 4);
  }
  return (
    <section className="section soft">
      <div className="wrap">
        <div className="section-head">
          <div><h2>Fresh from the tandoor</h2><p className="muted">Tap a dish to add it to your order.</p></div>
          <a className="link-arrow" href="/menu/">See the full menu <Icon.arrow size={18} /></a>
        </div>
        {data ? <div className="dish-grid four">{picks.map((p) => <DishCard key={p.dish.menu_id} {...p} />)}</div> : <Loading slow={slow} rows={4} />}
      </div>
    </section>
  );
}

function HowItWorks() {
  const icons = [Icon.globe, Icon.mic, Icon.table, Icon.headset];
  return (
    <section className="section" id="how-it-works">
      <div className="wrap how">
        <div>
          <h2>As easy as sending a message</h2>
          <p>No long forms. Nothing is sent to the kitchen until you confirm the total.</p>
          <ol className="steps">
            {home.steps.map((s, i) => (
              <li key={s.step}><span className="mono">Step {i + 1} · {s.step}</span><h3>{s.title}</h3><p className="muted small">{s.text}</p></li>
            ))}
          </ol>
        </div>
        <div className="panel">
          <div className="panel-head">
            <div><h2 className="h-md">Your waiter, in your pocket</h2><p className="muted small">Connected to our PECHS and Gulshan-e-Iqbal kitchens.</p></div>
            <ChatLink path="/" className="btn btn-red">Start a chat</ChatLink>
          </div>
          <ul className="features">
            {home.features.map((f, i) => {
              const I = icons[i % icons.length];
              return <li key={f.title}><I /><h3>{f.title}</h3><p className="muted small">{f.text}</p></li>;
            })}
          </ul>
        </div>
      </div>
    </section>
  );
}

function Home() {
  return (
    <Page current="/">
      <Hero />
      <Popular />
      <HowItWorks />
      <Band title="Hungry yet?" text="Order in a minute, or save a table for tonight in Karachi.">
        <OrderButton className="btn btn-saffron" label="Order now" /><BookButton />
      </Band>
    </Page>
  );
}

mount(Home);
