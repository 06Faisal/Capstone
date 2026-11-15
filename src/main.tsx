import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import { applyTheme, initialTheme } from "./lib/theme";
import "./theme/global.css";

applyTheme(initialTheme());

createRoot(document.getElementById("root")!).render(<StrictMode><App /></StrictMode>);
