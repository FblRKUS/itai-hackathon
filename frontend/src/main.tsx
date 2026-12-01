import React from "react";
import { createRoot } from "react-dom/client";
import App from "./App";
import DispatchApp from "./DispatchApp";
import "@fontsource-variable/manrope";
import "./styles.css";
import "./dispatch.css";

// "/" — новый диспетчер, "/legacy" — прежний интерфейс сравнения (App.tsx без изменений).
const legacy = window.location.pathname.replace(/\/+$/, "") === "/legacy";

createRoot(document.getElementById("root")!).render(
  <React.StrictMode>{legacy ? <App /> : <DispatchApp />}</React.StrictMode>,
);
