// DEALS: the deals the restaurant has approved (staff app → Deals), with what's inside and the saving.
import { mount } from "../start.jsx";
import { api, useData } from "../api.js";
import { ChatLink, DealCard, LoadError, Loading, Page, PageHero } from "../ui.jsx";

function Deals() {
  const { data, error, slow, retry } = useData(() => api.deals());
  return (
    <Page current="/deals/">
      <PageHero eyebrow="Deals" title="Combos that save you money">
        <p>Tap <strong>Get this deal</strong> and the assistant asks for your choices, like which drink, then adds it to your cart.</p>
      </PageHero>
      <div className="wrap section-tight">
        {error && <LoadError retry={retry} what="the deals" />}
        {!error && !data && <Loading slow={slow} what="the deals" />}
        {data && !data.length && (
          <div className="empty">
            <p><strong>No deals running right now.</strong> New ones appear here as soon as the restaurant adds them.</p>
            <ChatLink path="/menu" className="btn btn-red">See the menu</ChatLink>
          </div>
        )}
        {data && data.length > 0 && <div className="deal-grid on-light">{data.map((d) => <DealCard key={d.deal_id} deal={d} />)}</div>}
      </div>
    </Page>
  );
}

mount(Deals);
