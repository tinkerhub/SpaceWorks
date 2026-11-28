import React from "react";
import ReactDOM from "react-dom/client";
import { QueryClientProvider } from "@tanstack/react-query";
import { BrowserRouter } from "react-router-dom";

import App from "./App";
import { AppErrorBoundary } from "./components/AppErrorBoundary";
import { ToastProvider } from "./components/ui/Toast";
import "./index.css";
import { cleanupLegacyAccessToken } from "./lib/api";
import { queryClient } from "./lib/queryClient";
import { TenantProvider } from "./lib/tenant";
import { readStorage } from "./lib/safeStorage";
import { pruneExpiredOfflineStates } from "./features/staff/eventCheckInOfflineStore";
// DS motion/route-transition: releases a waiting View Transition once the new page has rendered (or replays the
// CSS entrance on [data-sw-main]), moves focus to the main region on a page change, and restores scroll on back.
import { RouteTransitionGate } from "../vendor/spaceworks-design-system/motion/route-transition/react/RouteTransitionGate";
import { ScrollManager } from "../vendor/spaceworks-design-system/motion/route-transition/react/ScrollManager";

if (readStorage("makerspace.theme") === "dark") {
  document.documentElement.classList.add("dark");
}
cleanupLegacyAccessToken();
void pruneExpiredOfflineStates().catch(() => undefined);
if (import.meta.env.PROD && "serviceWorker" in navigator) {
  window.addEventListener("load", () => {
    void navigator.serviceWorker.register("/sw.js");
  });
}

ReactDOM.createRoot(document.getElementById("root") as HTMLElement).render(
  <React.StrictMode>
    <QueryClientProvider client={queryClient}>
      <TenantProvider>
        <BrowserRouter>
          {/* Before the app, so a page's own autofocus (later in the same commit) still wins over the main-region focus. */}
          <RouteTransitionGate />
          <ScrollManager />
          <ToastProvider>
            <AppErrorBoundary>
              <App />
            </AppErrorBoundary>
          </ToastProvider>
        </BrowserRouter>
      </TenantProvider>
    </QueryClientProvider>
  </React.StrictMode>,
);
