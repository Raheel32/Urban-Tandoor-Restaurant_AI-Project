// ABOUT: the restaurant's story, its kitchen, its journey and its people. All the words are in src/content.js
// (DUMMY content for now: replace it with the real story before real customers use the site).
import { mount } from "../start.jsx";
import { about, brand } from "../content.js";
import { BookButton, Eyebrow, Icon, OrderButton, Page, PageHero } from "../ui.jsx";

function About() {
  const icons = [Icon.flame, Icon.clock, Icon.flame];
  return (
    <Page current="/about/">
      <PageHero eyebrow={`About ${brand.name}`} title={about.title} />
      <div className="wrap section-tight about">
        <div className="about-text">
          {about.paragraphs.map((p) => <p key={p.slice(0, 20)}>{p}</p>)}
          <div className="hero-actions"><OrderButton /><BookButton className="btn btn-ghost-dark" /></div>
        </div>
        <aside className="about-card">
          <p className="urdu about-urdu" lang="ur">{brand.urdu}</p>
          <Eyebrow>What we stand for</Eyebrow>
          <ul className="values">
            {about.values.map((v) => <li key={v.title}><Icon.check /><div><h3>{v.title}</h3><p className="muted">{v.text}</p></div></li>)}
          </ul>
        </aside>
      </div>

      <section className="section steps-section">
        <div className="wrap">
          <div className="section-head center"><div><Eyebrow>Our kitchen</Eyebrow><h2>{about.kitchen.title}</h2></div></div>
          <ul className="features three">
            {about.kitchen.items.map((k, i) => {
              const I = icons[i % icons.length];
              return <li key={k.title}><span className="feature-icon"><I /></span><div><h3>{k.title}</h3><p className="muted">{k.text}</p></div></li>;
            })}
          </ul>
        </div>
      </section>

      <section className="section">
        <div className="wrap">
          <div className="section-head"><div><Eyebrow>Our journey</Eyebrow><h2>{about.journey.title}</h2></div></div>
          <ol className="journey">
            {about.journey.steps.map((j, i) => (
              <li key={j.title}><span className="step-no">{i + 1}</span><h3>{j.title}</h3><p className="muted">{j.text}</p></li>
            ))}
          </ol>
        </div>
      </section>

      <section className="section soft">
        <div className="wrap">
          <div className="section-head"><div><Eyebrow>Our team</Eyebrow><h2>{about.team.title}</h2></div>
            <p className="muted">{about.team.note}</p></div>
          <ul className="team">
            {about.team.people.map((p) => (
              <li key={p.role}>
                <span className="team-photo" aria-hidden="true"><Icon.person size={34} /></span>
                <h3>{p.role}</h3><p className="muted">{p.text}</p>
              </li>
            ))}
          </ul>
        </div>
      </section>

      <section className="cta">
        <div className="wrap cta-row">
          <div><h2>Come and taste it.</h2><p className="muted-light">Order now, or save a table at your nearest branch.</p></div>
          <div className="hero-actions"><OrderButton className="btn btn-saffron btn-lg" label="Order now" /><BookButton className="btn btn-ghost btn-lg" /></div>
        </div>
      </section>
    </Page>
  );
}

mount(About);
