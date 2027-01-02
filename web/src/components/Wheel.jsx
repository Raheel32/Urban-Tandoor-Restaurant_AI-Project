// THE WHEEL (docs/STAMP_CARD.md): one spin per completed order. The API picks the prize; the wheel only turns to it.
import { useEffect, useState } from "react";
import { api } from "../api.js";
import { useApp } from "../state.jsx";
import { Go, Spin as SpinIcon } from "./Icons.jsx";

const TURN_MS = 3200;
const calm = () => window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
const at = (deg, r) => [100 + r * Math.sin((deg * Math.PI) / 180), 100 - r * Math.cos((deg * Math.PI) / 180)];

export function Wheel({ prizes, onDone }) {
  const app = useApp();
  const [turn, setTurn] = useState(0);
  const [state, setState] = useState("ready");             // ready | turning | done
  const [won, setWon] = useState(null);
  const slots = prizes.length < 4 ? [...prizes, ...prizes] : prizes;      // a wheel with two pieces looks broken
  const size = 360 / slots.length;

  const spin = async () => {
    setState("turning");
    try {
      const { points } = await api.spin();
      const slot = Math.max(0, slots.indexOf(points));
      setTurn(360 * 5 - (slot * size + size / 2));          // the middle of the prize stops under the pointer
      setTimeout(() => { setWon(points); setState("done"); onDone(); }, calm() ? 0 : TURN_MS);
    } catch (e) {
      app.toast(e.message, "error");
      setState("ready");
    }
  };

  return (
    <section className="box stack wheel-box" aria-label="Wheel">
      <h2>{won ? "Mubarak ho!" : "Aap ka ek spin baaqi hai"}</h2>
      <div className="wheel">
        <span className="wheel-pin" aria-hidden="true" />
        <svg viewBox="0 0 200 200" aria-hidden="true" style={{ transform: `rotate(${turn}deg)`, transition: state === "ready" ? "none" : `transform ${TURN_MS}ms cubic-bezier(.12,.7,.1,1)` }}>
          {slots.map((p, i) => {
            const [x1, y1] = at(i * size, 96), [x2, y2] = at((i + 1) * size, 96), [tx, ty] = at((i + 0.5) * size, 64);
            return (
              <g key={i} className={`slice s${i % 2}${slots.length % 2 && i === slots.length - 1 ? " odd" : ""}`}>
                <path d={`M100 100 L${x1} ${y1} A96 96 0 0 1 ${x2} ${y2} Z`} />
                <text x={tx} y={ty} textAnchor="middle" dominantBaseline="central" transform={`rotate(${(i + 0.5) * size} ${tx} ${ty})`}>{p}</text>
              </g>
            );
          })}
          <circle cx="100" cy="100" r="16" />
        </svg>
      </div>
      <p role="status" aria-live="polite">{won ? <><strong>{won} points</strong> aap ke balance mein aa gaye.</> : "Har spin par points milte hain. 1 point = Rs. 1."}</p>
      {!won && <button type="button" className="btn" onClick={spin} disabled={state !== "ready"}>{state === "turning" ? "Ghoom raha hai…" : "Ghumayein"}</button>}
    </section>
  );
}

// "You have a spin": on the hub, and under a finished order. Shows nothing when there is none.
export function SpinHint({ when = true }) {
  const app = useApp();
  const [ready, setReady] = useState(false);
  const signedIn = !!app.account;
  useEffect(() => {
    if (!signedIn || !when) { setReady(false); return undefined; }
    let alive = true;
    api.card().then((c) => alive && setReady(!!c.spin?.ready)).catch(() => {});
    return () => { alive = false; };
  }, [signedIn, when]);
  if (!ready) return null;
  return (
    <button type="button" className="hub-row spin-hint" onClick={() => app.go("/account")}>
      <span className="hub-ic"><SpinIcon /></span><span className="hub-text"><strong>Aap ka ek spin baaqi hai</strong><span className="muted">Wheel ghumayein, points jeetein</span></span><Go />
    </button>
  );
}
