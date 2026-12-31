import React from "react";
import ReactDOM from "react-dom/client";
// First of all: a page opened in a window of its own wraps the timers before any page uses them.
import { IN_PANE, leaveToSignIn } from "./lib/windows/pane.js";
// Then this, so its marks are in place before anything measures the page.
import "./lib/hasMarks.js";
import "./index.css";
import "./commercial-console-native-tab.css";
import "./commercial-console-sidebar.css";
import "./commercial-card-shape-fixes.css";
import "./module-switcher-commercial.css";
import "./App.css";
import "./enterprise-design.css";
import "./general-settings-commercial.css";
import "./message-automation-commercial.css";
import "./master-data-ui.css";
import "./commercial-final-overrides.css";
import "./commercial-console-layout-fixes.css";
import "./roles-page-visibility-fix.css";
import "./save-buttons.css";
import "./web-fit.css";
import "./square-tabs.css";
import "./role-tags.css";
import "./mobile-app.css";
// Explicit extensions for Vite
import App from "./App.jsx";
import { installMobileDocuments } from "./lib/mobileDocuments.js";
import { installMobileLayout } from "./lib/mobileLayout.js";

// The phone app cannot print or download by itself (see mobileDocuments.js).
if (typeof window !== "undefined") { installMobileDocuments(); installMobileLayout(); }

// Gracefully recover if Vite dynamic chunk fails due to a new deployment
if (typeof window !== "undefined") {
  window.addEventListener("vite:preloadError", (event) => {
    event?.preventDefault?.();
    const key = "taskosphere_vite_preload_retry";
    const last = sessionStorage.getItem(key);
    const now = Date.now();
    if (!last || now - Number(last) > 10000) {
      sessionStorage.setItem(key, String(now));
      window.location.reload();
    }
  });

  // Chrome DevTools can inject a web-vitals observer whose reportAllChanges
  // callback can receive a missing performance entry during SPA navigation.
  // Suppress only that exact external instrumentation error; application
  // errors continue through the normal error handling path below.
  window.addEventListener("error", (event) => {
    const msg = String(event?.message || "");
    const stack = String(event?.error?.stack || "");
    if (
      msg === "Cannot read properties of undefined (reading 'startTime')" &&
      stack.includes("reportAllChanges") &&
      stack.includes("startTime")
    ) {
      event.preventDefault?.();
    }
  });

  // Keep dynamically-rendered form controls free of Chrome's form-field
  // Issues warnings without changing form submission behavior. Existing
  // names/labels are preserved; only missing accessibility metadata is added.
  let taskosphereFieldId = 0;
  const ensureFormFieldMetadata = (scope = document) => {
    const fields = scope.querySelectorAll?.("input, select, textarea") || [];
    fields.forEach((field) => {
      if (field instanceof HTMLInputElement && field.type === "hidden") return;

      const labelText = String(
        field.getAttribute("aria-label") ||
        field.getAttribute("placeholder") ||
        field.getAttribute("title") ||
        field.getAttribute("name") ||
        field.getAttribute("data-placeholder") ||
        "Form field"
      ).trim();

      if (!field.id) {
        taskosphereFieldId += 1;
        field.id = `taskosphere-field-${taskosphereFieldId}`;
      }

      // An aria-label provides an explicit accessible name without changing
      // the field's existing form name/value semantics.
      if (!field.getAttribute("aria-label")) {
        field.setAttribute("aria-label", labelText || "Form field");
      }
    });
  };

  const installFormFieldIssueFix = () => {
    ensureFormFieldMetadata(document);
    if (!document.body) return;

    const pendingNodes = [];
    let scheduled = false;

    const flush = () => {
      scheduled = false;
      const nodes = pendingNodes.splice(0, pendingNodes.length);
      for (const node of nodes) {
        if (node.nodeType === Node.ELEMENT_NODE) {
          ensureFormFieldMetadata(node);
        }
      }
    };

    const observer = new MutationObserver((records) => {
      for (const record of records) {
        for (const node of record.addedNodes) pendingNodes.push(node);
      }
      if (!scheduled && pendingNodes.length) {
        scheduled = true;
        queueMicrotask(flush);
      }
    });
    observer.observe(document.body, { childList: true, subtree: true });
  };

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", installFormFieldIssueFix, { once: true });
  } else {
    installFormFieldIssueFix();
  }

  window.addEventListener("error", (event) => {
    const msg = String(event?.message || "");
    if (
      msg.includes("Failed to load module script") ||
      msg.includes("Expected a JavaScript-or-Wasm module script") ||
      msg.includes("error loading dynamically imported module") ||
      msg.includes("Importing a module script failed")
    ) {
      const key = "taskosphere_chunk_mime_retry";
      const last = sessionStorage.getItem(key);
      const now = Date.now();
      if (!last || now - Number(last) > 10000) {
        sessionStorage.setItem(key, String(now));
        window.location.reload();
      }
    }
  });
}

// Install permission-aware, commercial workflow, and compatibility request guards before the application mounts.
import "./lib/permissionRequestGuard.js";
import "./lib/commercialStaffGuard.js";
import "./lib/profileUpdateCompat.js";
// OneNexa shell/module branding and EngageX module navigation.
import "./lib/writingExtensionsOff.js";
import "./module-branding.js";
import { watchSaveButtons } from "./lib/saveButtons.js";
watchSaveButtons();

/**
 * Taskosphere - Main Entry Point
 * Mounts the React application to the DOM.
 */

const rootElement = document.getElementById("root");

if (!rootElement) {
  console.error("Critical: Root element 'root' not found. Check your index.html.");
} else if (IN_PANE && window.location.pathname.startsWith("/login")) {
  leaveToSignIn();                       // signed out inside a window: the whole app goes to the sign-in page
} else {
  const root = ReactDOM.createRoot(rootElement);

  root.render(
    <React.StrictMode>
      {/* AuthProvider is already inside App.jsx. */}
      <App />
    </React.StrictMode>
  );
}
