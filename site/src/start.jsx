// Every page starts the same way: load the fonts and the design, then draw the page inside <div id="root">.
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import "@fontsource/bricolage-grotesque/400.css";
import "@fontsource/bricolage-grotesque/500.css";
import "@fontsource/bricolage-grotesque/600.css";
import "@fontsource/playfair/600.css";
import "@fontsource/playfair/700.css";
import "@fontsource/playfair/600-italic.css";
import "@fontsource/source-code-pro/500.css";
import "@fontsource/noto-nastaliq-urdu/400.css";
import "./styles.css";

export function mount(PageComponent) {
  createRoot(document.getElementById("root")).render(<StrictMode><PageComponent /></StrictMode>);
}
