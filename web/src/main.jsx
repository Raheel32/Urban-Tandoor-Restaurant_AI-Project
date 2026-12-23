// The app starts here: draw <App /> into <div id="root"> in index.html.
import React, { lazy, Suspense, useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import App from "./App.jsx";
// The fonts of the design (the same as the website's) travel WITH the app (no Google Fonts call), so the installed app looks right offline too.
import "@fontsource/bricolage-grotesque/latin-400.css";
import "@fontsource/bricolage-grotesque/latin-500.css";
import "@fontsource/bricolage-grotesque/latin-600.css";
import "@fontsource/playfair/latin-600.css";
import "@fontsource/playfair/latin-700.css";
import "@fontsource/source-code-pro/latin-500.css";
import "@fontsource/noto-nastaliq-urdu/arabic-400.css";  // Urdu script; loaded only when Urdu text is on the screen
import "./styles.css";

// #/rider is the riders' own screen (docs/RIDERS.md); everything else is the customer app. It is loaded only when opened.
const RiderApp = lazy(() => import("./rider/RiderApp.jsx"));
const atRider = () => /^#\/rider\b/.test(window.location.hash);
function Root() {
  const [rider, setRider] = useState(atRider());
  useEffect(() => {
    const change = () => setRider(atRider());
    window.addEventListener("hashchange", change);
    return () => window.removeEventListener("hashchange", change);
  }, []);
  return rider ? <Suspense fallback={null}><RiderApp /></Suspense> : <App />;
}

createRoot(document.getElementById("root")).render(
  <React.StrictMode>
    <Root />
  </React.StrictMode>,
);

// PHONE APP (PWA): the "service worker" (public/sw.js) keeps a copy of the app's files, so it opens fast and can be
// installed. Only in the built app (npm run build), never while developing, so you always see your newest code.
if (import.meta.env.PROD && "serviceWorker" in navigator) {
  window.addEventListener("load", () => {
    navigator.serviceWorker.register("/sw.js").catch(() => { /* the app works without it */ });
  });
}
