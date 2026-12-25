// Vite = the tool that runs the app while you work on it (npm run dev) and packs it into plain files (npm run build).
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  server: { port: 5175, host: true },     // host: true -> you can also open it on a phone or tablet (same Wi-Fi)
  preview: { port: 4175, host: true },
});
