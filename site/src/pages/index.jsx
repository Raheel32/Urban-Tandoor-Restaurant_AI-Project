// HOME: the dark hero with an example chat, popular dishes, how ordering works, deals, what the assistant can do,
// the branches, and one last "order now".
import { mount } from "../start.jsx";
import { api, useData } from "../api.js";
import { brand, home } from "../content.js";
import { BookButton, BranchCard, ChatLink, DealCard, DishCard, Eyebrow, Icon, Loading, ORDERABLE, OrderButton, Page } from "../ui.jsx";

function Hero() {
  return (
    <section className="hero">
      <div className="hero-glow" aria-hidden="true" />
      <p className="hero-urdu urdu" aria-hidden="true">تندور</p>
      <div className="wrap hero-grid">
        <div className="hero-copy">
          <Eyebrow>{home.eyebrow}</Eyebrow>
          <h1>{home.title[0]}<br /><em>{home.title[1]}</em></h1>
          <p className="lead">{home.intro}</p>
          <div className="hero-actions">
            <OrderButton className="btn btn-red btn-lg" />
            <BookButton className="btn btn-ghost btn-lg" />
          </div>
          <p className="hero-note"><Icon.globe size={16} /> English · Roman Urdu · اردو <span>·</span> <Icon.mic size={16} /> voice notes</p>
        </div>
        <div className="hero-chat" aria-label="Example of ordering in the chat">
          <div className="chat-head">
            <span className="chat-avatar"><Icon.flame size={18} /></span>
            <div><strong>Urban Tandoor</strong><span className="online">● online, replies in seconds</span></div>
          </div>
          <div className="chat-body">
            {home.chat.map((m, i) => <p key={i} className={`msg ${m.who}`}>{m.text}</p>)}
            <div className="msg bot typing" aria-hidden="true"><i /><i /><i /></div>
          </div>
          <ChatLink path="/" className="chat-input">Type your order… <Icon.arrow size={18} /></ChatLink>
        </div>
      </div>
    </section>
  );
}

function Popular() {
  const { data, slow, error } = useData(() => api.menu());
  if (error) return null;                                // the rest of the page still works
  if (!data) return <section className="section wrap"><Loading slow={slow} rows={4} /></section>;
  const byId = {};
  data.sections.forEach((s) => s.items.forEach((d) => { byId[d.menu_id] = { dish: d, category: s.category }; }));
  const onSale = (p) => p && ORDERABLE.has(p.dish.status);
  let picks = (data.popular || []).map((id) => byId[id]).filter(onSale);
  if (picks.length < 4) {                                // not enough sales yet: the first dish of each category
    picks = picks.concat(data.sections.map((s) => ({ dish: s.items.find((d) => ORDERABLE.has(d.status)), category: s.category }))
      .filter((p) => p.dish));
  }
  picks = picks.filter((p, i, all) => all.findIndex((q) => q.dish.menu_id === p.dish.menu_id) === i).slice(0, 4);
  return (
    <section className="section">
      <div className="wrap">
        <div className="section-head">
          <div><Eyebrow>Most ordered</Eyebrow><h2>The ones everyone asks for</h2></div>
          <a className="link-arrow" href="/menu/">Full menu <Icon.arrow size={18} /></a>
        </div>
        <div className="dish-grid">{picks.map((p) => <DishCard key={p.dish.menu_id} dish={p.dish} category={p.category} />)}</div>
      </div>
    </section>
  );
}

function Steps() {
  return (
    <section className="section steps-section">
      <div className="wrap">
        <div className="section-head center"><div><Eyebrow>How ordering works</Eyebrow><h2>As easy as sending a message</h2></div></div>
        <ol className="steps">
          {home.steps.map((s, i) => (
            <li key={s.title}><span className="step-no">{i + 1}</span><h3>{s.title}</h3><p className="muted">{s.text}</p></li>
          ))}
        </ol>
      </div>
    </section>
  );
}

function Deals() {
  const { data, error } = useData(() => api.deals());
  if (error || !data || !data.length) return null;       // no deals on offer: no section
  return (
    <section className="section deals-band">
      <div className="wrap">
        <div className="section-head">
          <div><Eyebrow>Deals</Eyebrow><h2>More food, less money</h2></div>
          <a className="link-arrow light" href="/deals/">All deals <Icon.arrow size={18} /></a>
        </div>
        <div className="deal-grid">{data.slice(0, 3).map((d) => <DealCard key={d.deal_id} deal={d} />)}</div>
      </div>
    </section>
  );
}

function Assistant() {
  const icons = [Icon.globe, Icon.mic, Icon.table, Icon.person];
  return (
    <section className="section">
      <div className="wrap assistant">
        <div>
          <Eyebrow>Meet the assistant</Eyebrow>
          <h2>Your waiter, in your pocket</h2>
          <p className="lead-dark">It knows every dish, price, deal and branch, and what's in stock right now. It never places an
            order until you've seen the total and pressed confirm.</p>
          <ChatLink path="/" className="btn btn-red"><Icon.chat />Start a chat</ChatLink>
        </div>
        <ul className="features">
          {home.features.map((f, i) => {
            const I = icons[i % icons.length];
            return <li key={f.title}><span className="feature-icon"><I /></span><div><h3>{f.title}</h3><p className="muted">{f.text}</p></div></li>;
          })}
        </ul>
      </div>
    </section>
  );
}

function Branches() {
  const { data, error } = useData(() => api.branches());
  if (error || !data) return null;
  return (
    <section className="section soft">
      <div className="wrap">
        <div className="section-head">
          <div><Eyebrow>Find us in {brand.city}</Eyebrow><h2>{data.length === 2 ? "Two branches" : `${data.length} branches`}, one menu</h2></div>
          <a className="link-arrow" href="/locations/">Branches and delivery <Icon.arrow size={18} /></a>
        </div>
        <div className="branch-grid">{data.map((b) => <BranchCard key={b.id} branch={b} />)}</div>
      </div>
    </section>
  );
}

function FinalCta() {
  return (
    <section className="cta">
      <div className="wrap cta-row">
        <div><h2>Hungry yet?</h2><p className="muted-light">Order in a minute, or save a table for tonight.</p></div>
        <div className="hero-actions"><OrderButton className="btn btn-saffron btn-lg" label="Order now" /><BookButton className="btn btn-ghost btn-lg" /></div>
      </div>
    </section>
  );
}

function Home() {
  return (
    <Page current="/" dark>
      <Hero />
      <Popular />
      <Steps />
      <Deals />
      <Assistant />
      <Branches />
      <FinalCta />
    </Page>
  );
}

mount(Home);
