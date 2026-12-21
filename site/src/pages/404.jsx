// PAGE NOT FOUND: Vercel and Netlify show 404.html for any address that doesn't exist.
import { mount } from "../start.jsx";
import { OrderButton, Page, PageHero } from "../ui.jsx";

function NotFound() {
  return (
    <Page current="">
      <PageHero eyebrow="404" title="This page went cold.">
        <p>The address may be old or mistyped. The menu is still hot, though.</p>
      </PageHero>
      <div className="wrap section-tight">
        <div className="hero-actions"><a className="btn btn-ghost-dark" href="/">Back to the home page</a><OrderButton /></div>
      </div>
    </Page>
  );
}

mount(NotFound);
