// BRANCHES: each branch with its map, address, opening hours (live: "Open now"), then the delivery areas.
import { mount } from "../start.jsx";
import { api, useData } from "../api.js";
import { pkr } from "../config.js";
import { BranchCard, LoadError, Loading, Page, PageHero } from "../ui.jsx";

function DeliveryAreas() {
  const { data } = useData(() => api.areas());
  if (!data) return null;
  const areas = (data.areas || []).filter((a) => a.active !== false);
  return (
    <section className="section-tight">
      <h2>Delivery</h2>
      {!data.enabled || !areas.length ? (
        <p className="muted">We deliver around both branches. Enter your address at checkout and we'll confirm the delivery charge.</p>
      ) : (
        <div className="table-wrap">
          <table className="areas">
            <thead><tr><th>Area</th><th>From branch</th><th>Delivery</th><th>Minimum order</th><th>About</th></tr></thead>
            <tbody>
              {areas.map((a) => (
                <tr key={a.zone_id || `${a.branch_id}-${a.area}`}>
                  <td>{a.area}</td><td>{a.branch_name}</td>
                  <td>{a.fee_pkr ? pkr(a.fee_pkr) : "Free"}{a.free_above_pkr ? <span className="muted small"> · free above {pkr(a.free_above_pkr)}</span> : null}</td>
                  <td>{a.min_order_pkr ? pkr(a.min_order_pkr) : "None"}</td>
                  <td>{a.eta_minutes ? `${a.eta_minutes} min` : "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

function Locations() {
  const branches = useData(() => api.branches());
  const settings = useData(() => api.settings());
  const phone = settings.data?.restaurant_phone;
  return (
    <Page current="/locations/">
      <PageHero eyebrow="Branches" title="Come and eat with us">
        <p>Opening hours update live. Book a table in the chat, or just walk in.</p>
      </PageHero>
      <div className="wrap section-tight">
        {branches.error && <LoadError retry={branches.retry} what="the branches" />}
        {!branches.error && !branches.data && <Loading slow={branches.slow} rows={2} what="the branches" />}
        {branches.data && <div className="branch-grid">{branches.data.map((b) => <BranchCard key={b.id} branch={b} map phone={phone} />)}</div>}
        <DeliveryAreas />
      </div>
    </Page>
  );
}

mount(Locations);
