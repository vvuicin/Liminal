/// <reference types="vite/client" />
import React from "react";
import ReactDOM from "react-dom/client";

import { App } from "./App";
import "./styles.css";
import "./design-system.css";
import "./card-interactions.css";
import "./scroll-fades.css";
import "./character-layout.css";
import "./report-layout.css";
import "./favorites-layout.css";
import "./card-sizes.css";
import { installScrollFades } from "./scroll-fades";
import { installReportHeights } from "./report-heights";

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode><App /></React.StrictMode>,
);

const removeScrollFades = installScrollFades(document.getElementById("root")!);
const removeReportHeights = installReportHeights(document.getElementById("root")!);
if (import.meta.hot) import.meta.hot.dispose(() => { removeReportHeights(); removeScrollFades(); });
