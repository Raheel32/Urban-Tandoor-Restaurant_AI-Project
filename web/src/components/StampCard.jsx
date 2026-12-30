// The stamps themselves: a round seat for every order, filled with the tandoor flame. Used on the hub, home and the card.
import { Flame } from "./Icons.jsx";

export function Stamps({ have, every }) {
  return (
    <span className="stamps" role="img" aria-label={`${have} of ${every} stamps`}>
      {Array.from({ length: every }, (_, i) => (
        <span key={i} className={`stamp${i < have ? " on" : i === every - 1 ? " last" : ""}`}>{i < have ? <Flame /> : i === every - 1 ? "★" : i + 1}</span>
      ))}
    </span>
  );
}
