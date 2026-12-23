// Vite builds the website. It has SEVEN real pages (better for Google than one page with #/ addresses):
// index.html is the home page, and each folder (menu/, deals/ ...) holds one more page's index.html, so the
// addresses are /menu/, /deals/ ... on your PC and on any host. Each page loads its own file from src/pages/.
import { resolve } from "node:path";
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

const pages = ["index", "menu", "deals", "locations", "about", "contact", "track", "404"];

export default defineConfig({
  plugins: [react()],
  appType: "mpa",                // many real pages: an unknown address shows 404, not the home page
  server: { port: 5174 },        // the customer app (web/) uses 5173, so both can run together
  preview: { port: 4174 },
  build: {
    rollupOptions: { input: Object.fromEntries(pages.map((p) => [p, resolve(__dirname, p === "index" || p === "404" ? `${p}.html` : `${p}/index.html`)])) },
  },
});
