import React from "react";
import ReactDOM from "react-dom/client";
import { BrowserRouter, Route, Routes } from "react-router-dom";
import App from "./App";
import Guide from "./pages/Guide";
import Dashboard from "./pages/Dashboard";
import Backtest from "./pages/Backtest";
import Observability from "./pages/Observability";
import Pairs from "./pages/Pairs";
import Research from "./pages/Research";
import Decisions from "./pages/Decisions";
import Settings from "./pages/Settings";
import "./index.css";

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <BrowserRouter>
      <Routes>
        <Route element={<App />}>
          <Route path="/" element={<Guide />} />
          <Route path="/dashboard" element={<Dashboard />} />
          <Route path="/pairs" element={<Pairs />} />
          <Route path="/decisions" element={<Decisions />} />
          <Route path="/backtest" element={<Backtest />} />
          <Route path="/observability" element={<Observability />} />
          <Route path="/research" element={<Research />} />
          <Route path="/settings" element={<Settings />} />
        </Route>
      </Routes>
    </BrowserRouter>
  </React.StrictMode>,
);
