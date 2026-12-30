// "Khabar is phone par bhejein": messages about ONE order, also when the app is closed (docs/NOTIFICATIONS.md).
// The browser's question is only asked after the customer pressed the button: a question nobody asked for gets "Block".
import { useEffect, useState } from "react";
import { api, store } from "../api.js";
import { useApp } from "../state.jsx";

const bytes = (b64) => Uint8Array.from(atob(b64.replace(/-/g, "+").replace(/_/g, "/")), (c) => c.charCodeAt(0));
const isIPhone = /iPhone|iPad|iPod/.test(navigator.userAgent);
const works = "serviceWorker" in navigator && "PushManager" in window && "Notification" in window;

export function PhoneNews({ orderNo }) {
  const app = useApp();
  const [state, setState] = useState(() => (store.get("ut_news") === orderNo ? "on" : "ask"));
  const [ready, setReady] = useState(false);                        // the helper (sw.js) runs only in the real, built app
  useEffect(() => { if (works) navigator.serviceWorker.getRegistration().then((r) => setReady(!!r)).catch(() => {}); }, []);

  if (!works && isIPhone) {
    return <p className="muted" style={{ margin: 0 }}>🔔 iPhone par khabar ke liye: Share dabayein, phir “Add to Home Screen”, aur app wahan se kholein.</p>;
  }
  if (!works || !ready) return null;
  if (state === "on") return <div className="note" role="status">🔔 Khabar is phone par aaye gi, app band ho tab bhi.</div>;
  if (state === "blocked" || Notification.permission === "denied") {
    return <p className="muted" style={{ margin: 0 }}>🔕 Is browser mein notifications band hain. Browser ki settings mein is site ko ijazat dein.</p>;
  }
  const turnOn = async () => {
    setState("busy");
    try {
      const answer = await Notification.requestPermission();
      if (answer !== "granted") return setState(answer === "denied" ? "blocked" : "ask");
      const helper = await navigator.serviceWorker.ready;
      const { key } = await api.pushKey();
      const make = () => helper.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: bytes(key) });
      const sub = await make().catch(async () => {                   // an old subscription with another key: start again
        await (await helper.pushManager.getSubscription())?.unsubscribe();
        return make();
      });
      const { endpoint, keys } = sub.toJSON();
      await api.pushOn(app.sid, orderNo, { endpoint, p256dh: keys.p256dh, auth: keys.auth });
      store.set("ut_news", orderNo);
      return setState("on");
    } catch {
      app.toast("Khabar on nahi ho saki. Order yahin chalta rahe ga.", "warn");
      return setState("ask");
    }
  };
  return <button className="btn outline" onClick={turnOn} disabled={state === "busy"}>🔔 {state === "busy" ? "On ho raha hai…" : "Order ki khabar is phone par bhejein"}</button>;
}
