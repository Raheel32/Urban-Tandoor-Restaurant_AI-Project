// Every page starts the same way: load the fonts and the design, then draw the page inside <div id="root">.
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import "@fontsource/manrope/400.css";
import "@fontsource/manrope/600.css";
import "@fontsource/manrope/700.css";
import "@fontsource/fraunces/600.css";
import "@fontsource/fraunces/700.css";
import "@fontsource/fraunces/600-italic.css";
import "@fontsource/noto-nastaliq-urdu/400.css";
import "./styles.css";

export function mount(PageComponent) {
  createRoot(document.getElementById("root")).render(<StrictMode><PageComponent /></StrictMode>);
}
