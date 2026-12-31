import React, { Suspense, memo, useEffect, useState, useSyncExternalStore } from "react";
import { lazyPending } from "@/lib/lazyWithRetry.js";
import { BrowserRouter, useLocation } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { AuthProvider } from "@/contexts/AuthContext";
import { BackupProvider } from "@/contexts/BackupContext";
import { Toaster } from "@/components/ui/sonner";
import AppRoutes from "./AppRoutes.jsx";
import { useLoading } from "./lib/api";
import { IN_PANE } from "@/lib/windows/pane";
import GifLoader from "@/components/ui/GifLoader.jsx";
import ReminderPopupManager from "@/components/layout/ReminderPopupManager.jsx";
import { MinimizedFormsProvider } from "@/contexts/MinimizedFormsContext";
import MinimizedFormsDock from "@/components/layout/MinimizedFormsDock";
import { DocumentUploadProvider } from "@/contexts/DocumentUploadContext.jsx";
import { ROCDumpUploadProvider } from "@/contexts/ROCDumpUploadContext.jsx";
import ROCDumpUploadDock from "@/components/layout/ROCDumpUploadDock.jsx";
import "./commercial-business-ui.css";
import "./email-google-oauth.css";
import "./module-branding.css";
import "./module-branding.js";
import "./header-tabs-canonical.css";
import "./ui-layout-fixes.css";
import "./module-switcher-commercial.css";
import "./people-matrix-page-frame.css";
import "./square-corners.css"; // keep last: catch-all for non-curvy design

const BottomLoadingBar = memo(function BottomLoadingBar() {
  const loading = useLoading();
  if (!loading) return null;
  return <div className="taskosphere-loading-bar" style={{ position: "fixed", bottom: 0, left: 0, width: "30%", height: 3, background: "linear-gradient(90deg, #7F77DD, #1F6FB2)", zIndex: 9999, pointerEvents: "none" }} />;
});

const ROUTE_PREFETCHERS = {
  "/dashboard": () => import("./pages/Dashboard.jsx"),
  "/tasks": () => import("./pages/Tasks.jsx"),
  "/todos": () => import("./pages/TodoDashboard.jsx"),
  "/attendance": () => import("./pages/Attendance.jsx"),
  "/reminders": () => import("./pages/Reminders.jsx"),
  "/action-center": () => import("./pages/ActionCenter.jsx"),
  "/compliance-dashboard": () => import("./pages/ComplianceDashboard.jsx"),
  "/compliance": () => import("./pages/CompliancePage.jsx"),
  "/gst-reconciliation": () => import("./pages/GSTReconciliation.jsx"),
  "/trademark-sphere": () => import("./pages/TrademarkSphere.jsx"),
  "/roc-sphere": () => import("./pages/ROCSpherePage.jsx"),
  "/databridge": () => import("./pages/Databridge.jsx"),
  "/records-dashboard": () => import("./pages/RecordsDashboard.jsx"),
  "/clients": () => import("./pages/Clients.jsx"),
  "/client-proposals-dashboard": () => import("./pages/ClientProposalsDashboard.jsx"),
  "/leads": () => import("./pages/Leads.jsx"),
  "/quotations": () => import("./pages/Quotations.jsx"),
  "/document-checklist": () => import("./pages/DocumentChecklist.jsx"),
  "/finix-dashboard": () => import("./pages/FinixDashboard.jsx"),
  "/invoicing": () => import("./pages/Invoicing.jsx"),
  "/bank-accounts": () => import("./pages/BankAccounts.jsx"),
  "/accounting-reports": () => import("./pages/AccountingReports.jsx"),
  "/people-matrix": () => import("./pages/PeopleMatrixDashboard.jsx"),
  "/reports": () => import("./pages/Reports.jsx"),
  "/activity-tracker": () => import("./pages/ActivityTracker.jsx"),
  "/users": () => import("./pages/Users.jsx"),
  "/admin/users": () => import("./pages/Users.jsx"),
  "/master-console": () => import("./pages/MasterConsole.jsx"),
  "/automation/approvals": () => import("@/components/PendingApprovalsPanel.jsx"),
  "/activate-license": () => import("./pages/LicenseActivation.jsx"),
};

const prefetchedRoutes = new Set();
function prefetchRoute(path) {
  if (prefetchedRoutes.has(path)) return;
  const loader = ROUTE_PREFETCHERS[path];
  if (!loader) return;
  prefetchedRoutes.add(path);
  try {
    const promise = loader();
    if (promise && typeof promise.catch === "function") {
      promise.catch(() => { prefetchedRoutes.delete(path); });
    }
  } catch (err) {
    prefetchedRoutes.delete(path);
  }
}

/** Thin bar at the top while a page file is downloading, shown only if it takes longer than a blink. */
function NavProgressBar() {
  const n = useSyncExternalStore(lazyPending.subscribe, lazyPending.get, () => 0);
  const [show, setShow] = useState(false);
  useEffect(() => {
    if (!n) { setShow(false); return undefined; }
    const t = setTimeout(() => setShow(true), 120);
    return () => clearTimeout(t);
  }, [n]);
  return show ? <div className="ts-nav-bar" role="progressbar" aria-label="Loading page" /> : null;
}

// Modules, so the pages you are most likely to open next are downloaded first.
const WARM_GROUPS = [
  ["/dashboard", "/tasks", "/todos", "/attendance", "/reminders", "/action-center"],
  ["/compliance-dashboard", "/compliance", "/gst-reconciliation", "/trademark-sphere", "/roc-sphere", "/lexdraft", "/docmatic", "/databridge"],
  ["/records-dashboard", "/clients"],
  ["/client-proposals-dashboard", "/leads", "/quotations", "/document-checklist"],
  ["/finix-dashboard", "/invoicing", "/bank-accounts", "/accounting-reports"],
  ["/people-matrix", "/reports", "/activity-tracker", "/users"],
];

/** After the app has settled, quietly download the other pages while the device is idle, current module first, so a
 *  later tap does not wait for the network. Skipped on data-saver and very slow connections. */
function useIdleWarmup() {
  const location = useLocation();
  useEffect(() => {
    const c = navigator.connection;
    if (c && (c.saveData || /(^|-)2g$/.test(c.effectiveType || ""))) return undefined;
    const here = location.pathname;
    const mine = WARM_GROUPS.find((g) => g.some((p) => here === p || here.startsWith(p + "/"))) || [];
    const queue = [...mine, ...WARM_GROUPS.flat().filter((p) => !mine.includes(p))];
    let stopped = false; let timer;
    const idle = window.requestIdleCallback || ((fn) => setTimeout(() => fn({ timeRemaining: () => 10 }), 200));
    const step = () => {
      if (stopped || !queue.length) return;
      prefetchRoute(queue.shift());
      timer = idle(() => { timer = setTimeout(step, 400); }, { timeout: 3000 });
    };
    const start = setTimeout(() => { timer = idle(step, { timeout: 4000 }); }, 2500);
    return () => { stopped = true; clearTimeout(start); clearTimeout(timer); };
  }, [location.pathname]);
}

function RoutePrefetcher() {
  useIdleWarmup();
  useEffect(() => {
    const warm = (event) => {
      const target = event.target?.closest?.("a[href]");
      if (!target) return;
      const href = target.getAttribute("href");
      if (!href || !href.startsWith("/")) return;
      prefetchRoute(href.split("?")[0].split("#")[0]);
    };
    document.addEventListener("pointerdown", warm, { passive: true });
    document.addEventListener("pointerover", warm, { passive: true });
    document.addEventListener("focusin", warm);
    return () => {
      document.removeEventListener("pointerdown", warm);
      document.removeEventListener("pointerover", warm);
      document.removeEventListener("focusin", warm);
    };
  }, []);
  return null;
}

const BUSINESS_PAGE_TITLES = {
  "/compliance-dashboard": "CompliGenie Dashboard", "/tasks": "Tasks", "/todos": "To Do", "/attendance": "Attendance", "/reminders": "Reminders", "/action-center": "Action Center", "/visits": "Client Visits", "/aiweave": "AIWeave",
  "/compliance": "Compliance Tracker", "/gst-reconciliation": "GST Sphere", "/gst-sphere": "GST Sphere", "/trademark-sphere": "Trademark Sphere", "/roc-sphere": "ROC Sphere", "/lexdraft": "LexDraft", "/docmatic": "DocMatic", "/databridge": "Databridge", "/mis-report": "MIS Report", "/salary-slips": "Salary Slip Generator",
  "/records-dashboard": "ClientSync Dashboard", "/client-approvals": "Client Approvals", "/dsc": "DSC Register", "/documents": "Document Register", "/documents-depot": "Documents Depot", "/clients": "Clients", "/passwords": "Password Vault",
  "/client-proposals-dashboard": "LeadSense Dashboard", "/leads": "Lead Management", "/quotations": "Quotations", "/document-checklist": "Document Checklist", "/finix-dashboard": "Finix", "/invoicing": "Sales & Invoicing", "/purchase": "Purchase", "/bank-accounts": "Bank Accounts", "/chart-of-accounts": "Chart of Accounts", "/journal-entries": "Journal Entries", "/accounting-reports": "Accounting Reports",
  "/people-matrix": "People Matrix", "/users": "Users", "/admin/users": "Users", "/leave": "Leave", "/payroll": "Payroll", "/hr": "Human Resources", "/recruitment": "Recruitment", "/performance": "Performance", "/reports": "Reports", "/activity-tracker": "Activity Tracker", "/settings/general": "General Settings", "/settings/email": "Email Accounts", "/settings/organisation-email": "Organisation Email", "/settings/google-drive": "Google Drive", "/settings/whatsapp": "Message Automation", "/settings/backup": "Backup & Restore", "/admin-dashboard": "Admin Dashboard", "/permission-matrix": "Permission Matrix", "/master-data": "Master Data", "/roles": "Roles & Access", "/contact-details": "Contact Details", "/departments": "Departments", "/admin/business-partners": "Business Partners", "/master-console": "Commercial Console", "/master-console/website": "Website Studio", "/automation/approvals": "Automation Approvals",
};

const BUSINESS_LANDING_PATHS = new Set(["/dashboard", "/finix-dashboard", "/compliance-dashboard", "/records-dashboard", "/client-proposals-dashboard", "/people-matrix", "/admin-dashboard", "/master-console"]);

function BusinessPageDesignScope() {
  const location = useLocation();
  useEffect(() => {
    const path = location.pathname;
    const title = BUSINESS_PAGE_TITLES[path] || Object.entries(BUSINESS_PAGE_TITLES).sort((a, b) => b[0].length - a[0].length).find(([prefix]) => path.startsWith(`${prefix}/`))?.[1] || path.split("/").filter(Boolean).pop()?.replace(/-/g, " ").replace(/\b\w/g, (c) => c.toUpperCase()) || "Business Workspace";
    document.documentElement.style.setProperty("--business-page-title", JSON.stringify(title));
    document.body.dataset.businessRoute = path;
    document.body.classList.toggle("biz-dashboard-home", BUSINESS_LANDING_PATHS.has(path));
    document.body.classList.toggle("biz-section-landing", /^(\/finix-dashboard|\/compliance-dashboard|\/records-dashboard|\/client-proposals-dashboard|\/people-matrix)$/.test(path));
    document.body.classList.toggle("biz-master-console", path === "/master-console");
    return () => {
      document.body.classList.remove("biz-dashboard-home", "biz-section-landing", "biz-master-console");
      delete document.body.dataset.businessRoute;
    };
  }, [location.pathname]);
  return null;
}

function WebsiteSurfaceScope() {
  const location = useLocation();
  useEffect(() => {
    const isWebsite = location.pathname === "/" || location.pathname === "/website";
    const isBuilder = location.pathname.startsWith("/master-console/website");
    document.body.classList.toggle("website-surface", isWebsite || isBuilder);
    document.body.classList.toggle("website-builder-surface", isBuilder);
    return () => document.body.classList.remove("website-surface", "website-builder-surface");
  }, [location.pathname]);
  return null;
}

const queryClient = new QueryClient({ defaultOptions: { queries: { staleTime: 5 * 60 * 1000, gcTime: 10 * 60 * 1000, retry: 1, refetchOnWindowFocus: false, refetchOnReconnect: false } } });

export default function App() {
  return <QueryClientProvider client={queryClient}><AuthProvider><BrowserRouter><BackupProvider><WebsiteSurfaceScope /><BusinessPageDesignScope /><MinimizedFormsProvider><ROCDumpUploadProvider><DocumentUploadProvider><BottomLoadingBar /><NavProgressBar />{!IN_PANE && <><RoutePrefetcher /><ReminderPopupManager /></>}<MinimizedFormsDock /><ROCDumpUploadDock /><Suspense fallback={<GifLoader />}><AppRoutes /></Suspense><Toaster position="top-center" closeButton offset="calc(50vh - 40px)" gap={10} duration={3000} toastOptions={{ className: 'ts-pill-toast' }} /></DocumentUploadProvider></ROCDumpUploadProvider></MinimizedFormsProvider></BackupProvider></BrowserRouter></AuthProvider></QueryClientProvider>;
}
