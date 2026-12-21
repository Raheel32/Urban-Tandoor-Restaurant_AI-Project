// ABOUT: the restaurant's story and what it stands for. The words are in src/content.js.
import { mount } from "../start.jsx";
import { about, brand } from "../content.js";
import { BookButton, Eyebrow, Icon, OrderButton, Page, PageHero } from "../ui.jsx";

function About() {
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
    </Page>
  );
}

mount(About);
