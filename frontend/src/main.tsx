import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import { IS_DRIVER_APP } from "./lib/sites";
import { applyTheme, initialTheme } from "./lib/theme";
import "./theme/global.css";

applyTheme(initialTheme());

createRoot(document.getElementById("root")!).render(<StrictMode><App /></StrictMode>);

// The driver app keeps itself on the phone, so it still opens with no signal (public/sw.js).
if (IS_DRIVER_APP && import.meta.env.PROD && "serviceWorker" in navigator) {
  window.addEventListener("load", () => { void navigator.serviceWorker.register("/sw.js"); });
}
