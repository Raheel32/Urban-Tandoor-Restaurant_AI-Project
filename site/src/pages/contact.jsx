// CONTACT: chat, call or WhatsApp, the branches, and a message box. The website has no mail server, so the message
// box hands your words to WhatsApp (when a number is set) or to the chat. Nothing is stored by the website itself.
import { useState } from "react";
import { mount } from "../start.jsx";
import { api, useData } from "../api.js";
import { contact } from "../content.js";
import { APP_URL, whatsappLink } from "../config.js";
import { BranchCard, ChatLink, Icon, Page, PageHero } from "../ui.jsx";

function MessageBox() {
  const [name, setName] = useState("");
  const [text, setText] = useState("");
  const message = `${name ? `Hi, I'm ${name}. ` : ""}${text}`.trim();
  const wa = whatsappLink(message);
  const send = (e) => {
    e.preventDefault();
    if (!text.trim()) return;
    if (wa) window.open(wa, "_blank", "noopener");
    else if (window.UrbanTandoor) window.UrbanTandoor.open({ path: "/", prefill: message.slice(0, 200) });
    else window.open(`${APP_URL}/#/`, "_blank", "noopener");          // the chat bubble couldn't load: open the app
  };
  return (
    <form className="message-box" onSubmit={send}>
      <h2>Send us a message</h2>
      <label className="field"><span>Your name</span><input value={name} onChange={(e) => setName(e.target.value)} maxLength={60} autoComplete="name" /></label>
      <label className="field"><span>Message</span>
        <textarea rows={5} value={text} onChange={(e) => setText(e.target.value)} maxLength={wa ? 1000 : 180} required
                  placeholder="e.g. Can I book for 20 people on Saturday?" />
      </label>
      <button className="btn btn-red" type="submit">{wa ? <><Icon.whatsapp />Send on WhatsApp</> : <><Icon.chat />Send in the chat</>}</button>
      <p className="muted small">{wa ? "Opens WhatsApp with your message ready to send." : "Opens our chat with your message ready to send."}</p>
    </form>
  );
}

function Contact() {
  const settings = useData(() => api.settings());
  const branches = useData(() => api.branches());
  const phone = settings.data?.restaurant_phone;
  const wa = whatsappLink("Assalam o alaikum! ");
  return (
    <Page current="/contact/">
      <PageHero eyebrow="Contact" title={contact.title}><p>{contact.intro}</p></PageHero>
      <div className="wrap section-tight">
        <div className="ways">
          <ChatLink path="/" className="way"><span className="feature-icon"><Icon.chat /></span><strong>Chat with us</strong>
            <span className="muted small">Fastest: orders, bookings, questions. Ask for a person any time.</span></ChatLink>
          {phone && <a className="way" href={`tel:${phone.replace(/[^\d+]/g, "")}`}><span className="feature-icon"><Icon.phone /></span>
            <strong>Call {phone}</strong><span className="muted small">For anything urgent about an order.</span></a>}
          {wa && <a className="way" href={wa} target="_blank" rel="noopener"><span className="feature-icon"><Icon.whatsapp /></span>
            <strong>WhatsApp</strong><span className="muted small">Order or ask on WhatsApp, same assistant.</span></a>}
          <ChatLink path="/account" className="way"><span className="feature-icon"><Icon.bag /></span><strong>Track an order</strong>
            <span className="muted small">See where your food is, or report a problem with it.</span></ChatLink>
        </div>
        <div className="contact-grid">
          <MessageBox />
          <div className="contact-branches">
            {(branches.data || []).map((b) => <BranchCard key={b.id} branch={b} phone={phone} />)}
          </div>
        </div>
      </div>
    </Page>
  );
}

mount(Contact);
