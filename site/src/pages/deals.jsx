// DEALS: the deals the restaurant has approved (staff app → Deals). The one that saves the most is shown big.
import { mount } from "../start.jsx";
import { api, useData } from "../api.js";
import { Band, ChatLink, DealCard, LoadError, Loading, Page, PageHero } from "../ui.jsx";

function Deals() {
  const { data, error, slow, retry } = useData(() => api.deals());
  const [best, ...rest] = [...(data || [])].sort((a, b) => (b.saving_pkr || 0) - (a.saving_pkr || 0));
  return (
    <Page current="/deals/">
      <PageHero eyebrow="Dine-in, pickup and delivery" title="Feast deals & combos">
        <p>For family dinners, office lunches and late-night cravings. Tap a deal, choose your drink or side, and it goes in your cart.</p>
      </PageHero>
      <div className="wrap" style={{ paddingBottom: 32 }}>
        {error && <LoadError retry={retry} what="the deals" />}
        {!error && !data && <Loading slow={slow} what="the deals" />}
        {data && !best && (
          <div className="empty">
            <p><strong>No deals running right now.</strong> New ones appear here as soon as the restaurant adds them.</p>
            <a href="/menu/" className="btn btn-red">See the menu</a>
          </div>
        )}
        {best && <DealCard deal={best} big />}
      </div>
      {rest.length > 0 && (
        <section className="section soft"><div className="wrap"><div className="deal-grid">{rest.map((d) => <DealCard key={d.deal_id} deal={d} />)}</div></div></section>
      )}
      <Band eyebrow="Order in Roman Urdu or English" title="Not sure which one?"
            text="Tell the assistant how many people are eating and it suggests a deal.">
        <ChatLink path="/" say="Hum 4 log hain, konsi deal achi rahegi?" className="btn btn-saffron">Ask in the chat</ChatLink>
      </Band>
    </Page>
  );
}

mount(Deals);
