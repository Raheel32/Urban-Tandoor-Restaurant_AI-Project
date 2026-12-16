// The app starts here: draw <App /> into <div id="root"> in index.html.
import React from "react";
import { createRoot } from "react-dom/client";
import App from "./App.jsx";
// The two fonts of the design travel WITH the app (no Google Fonts call), so the installed app looks right offline too.
import "@fontsource/manrope/latin-400.css";
import "@fontsource/manrope/latin-500.css";
import "@fontsource/manrope/latin-600.css";
import "@fontsource/manrope/latin-700.css";
import "@fontsource/manrope/latin-800.css";
import "@fontsource/fraunces/latin-700.css";
import "@fontsource/noto-nastaliq-urdu/arabic-400.css";  // Urdu script; loaded only when Urdu text is on the screen
import "./styles.css";

createRoot(document.getElementById("root")).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>,
);

// PHONE APP (PWA): the "service worker" (public/sw.js) keeps a copy of the app's files, so it opens fast and can be
// installed. Only in the built app (npm run build), never while developing, so you always see your newest code.
if (import.meta.env.PROD && "serviceWorker" in navigator) {
  window.addEventListener("load", () => {
    navigator.serviceWorker.register("/sw.js").catch(() => { /* the app works without it */ });
  });
}
