// The banners on the first screen: the restaurant's photos, then its deals (app/banners.py). The customer swipes them; they
// never move by themselves, so nothing slides away while somebody reads it.
import { useEffect, useState } from "react";
import { api, imageUrl, rs } from "../api.js";
import { useApp } from "../state.jsx";

export default function Banners({ branchId }) {
  const app = useApp();
  const [list, setList] = useState([]);
  useEffect(() => {
    let alive = true;
    api.banners(branchId).then((b) => alive && setList(b)).catch(() => alive && setList([]));      // no banners is fine
    return () => { alive = false; };
  }, [branchId]);
  if (!list.length) return null;
  return (
    <section className="banners" aria-label="Offers">
      {list.map((b) => {
        const open = b.open.kind === "deals" ? "/menu/Deals" : b.open.kind === "dish" ? `/menu/${b.open.category || ""}` : null;
        const inside = (
          <>
            {b.image && <img src={imageUrl(b.image)} alt="" loading="lazy" onError={(e) => { e.currentTarget.style.display = "none"; }} />}
            <span className="words">
              <strong>{b.title}</strong>
              {b.text && <span>{b.text}</span>}
              {b.price_pkr != null && <span className="price">{rs(b.price_pkr)}{b.saving_pkr > 0 ? ` · ${rs(b.saving_pkr)} bachat` : ""}</span>}
            </span>
          </>
        );
        const look = `ad${b.image ? "" : " plain"}`;
        return open ? <button key={b.id} type="button" className={look} onClick={() => app.go(open)}>{inside}</button> : <div key={b.id} className={look}>{inside}</div>;
      })}
    </section>
  );
}
