import React, { createContext, useContext, useEffect, useMemo, useState } from "react";
import DownloadMenu from "@/components/website/DownloadMenu";
import LegalLinks from "@/components/website/LegalLinks";
import { LAUNCH_OFFER, launchOfferIsOn, plansWithoutPrice } from "./pricingPlans";
import { ensureFonts, fontStack, fontsUsedBy, textStyleCss } from "./fonts";
import { Link } from "react-router-dom";
import { lighter } from "@/lib/lightImage";
import {
  ArrowRight,
  Check,
  Play,
  Quote,
  Pencil,
  Copy,
  ChevronUp,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  Trash2,
  Eye,
  EyeOff,
  Image as ImageIcon,
  Plus,
  Menu,
  X
} from "lucide-react";

export const DEFAULT_BUILDER = {
  version: 6,
  activePageId: "home",
  pages: [{
    id: "home", name: "Home", slug: "/", visible: true,
    sections: [
      { id: "hero", type: "hero", title: "Hero", visible: true, layout: "split", data: {
        badge: "THE MODERN BUSINESS OPERATING SYSTEM",
        title: "Everything your business needs. Nothing scattered.",
        subtitle: "Task management, invoicing, accounting, HRMS, records, compliance and AI — connected in one intelligent workspace.",
        primaryText: "Explore ONENEXA", primaryHref: "#modules", secondaryText: "Sign in", secondaryHref: "/login", image: "/onenexa-logo.png", theme: "executive"
      }},
      { id: "features", type: "features", title: "Platform Modules", visible: true, layout: "cards", data: {
        heading: "One platform. Every business function.", subtitle: "Choose the capabilities your business needs and activate them through your commercial license.",
        items: [
          { title: "Task Management", description: "Projects, tasks, workflows, reminders and team visibility.", route: "/tasks" },
          { title: "Invoicing & Billing", description: "Quotations, invoices, purchases and customer billing.", route: "/invoicing" },
          { title: "Accounting & Banking", description: "Ledgers, banking, financial reports and audit controls.", route: "/accounting-reports" },
          { title: "HRMS & People", description: "Attendance, leave, payroll, recruitment and staff activity.", route: "/people-matrix" },
          { title: "Compliance & GST", description: "GST reconciliation, ROC, trademark and legal dates.", route: "/compliance-dashboard" },
          { title: "ClientSync", description: "Client records, DSC repository, documents and approvals.", route: "/records-dashboard" },
          { title: "AI & Automation", description: "Intelligent document processing and operational assistance.", route: "/ai-reader" }
        ]
      }},
      { id: "why", type: "text", title: "Why ONENEXA", visible: true, data: { heading: "Run your business from one connected workspace", body: "Assign and track work, communicate with your team, manage documents, monitor productivity and keep financial and compliance operations connected — without scattering information across different systems." }},
      { id: "pricing", type: "pricing", title: "Pricing & Licenses", visible: true, data: { heading: "Transparent Commercial Licensing", subtitle: "Activate standalone modular packages or deploy the complete enterprise business suite.", items: plansWithoutPrice()}},
      { id: "cta", type: "cta", title: "Call to Action", visible: true, data: { heading: "Ready to build your ONENEXA workspace?", text: "Configure the capabilities your business needs and get started today.", button: "Sign in to workspace", href: "/login" }}
    ]
  }],
  global: {
    header: {
      sticky: true,
      showLogin: true,
      logo: true,
      loginText: "Sign in",
      buttonText: "Sign in",
      buttonHref: "/login",
      items: [
        { label: "Home", destination: "/" },
        { label: "About", destination: "#about" },
        { label: "Services", destination: "#features" },
        { label: "Pricing", destination: "#pricing" },
        { label: "Contact", destination: "#contact" }
      ]
    },
    footer: {
      show: true,
      company: "ONENEXA",
      text: "A configurable commercial business operating system.",
      copyright: "© 2026 ONENEXA. All rights reserved.",
      email: "",
      phone: "",
      address: "",
      socials: {
        instagram: "",
        facebook: "",
        linkedin: "",
        youtube: "",
        x: "",
        whatsapp: ""
      }
    },
    design: {
      primary: "#102A56",
      accent: "#16C7A2",
      background: "#FFFFFF",
      text: "#0F172A",
      font: "Plus Jakarta Sans",
      radius: "16",
      width: "wide"
    }
  },
  media: []
};

const pageIdForNav = (builder) => builder?.activePageId || builder?.pages?.[0]?.id || "home";

const cssUrl = (url) => url ? `url("${String(url).replace(/"/g, '\\"')}")` : "none";

export const sectionStyle = (section, design = {}) => {
  const s = section?.style || {};
  return {
    backgroundColor: s.backgroundColor || "transparent",
    backgroundImage: s.backgroundImage ? cssUrl(s.backgroundImage) : "none",
    backgroundSize: s.backgroundSize || "cover",
    backgroundPosition: s.backgroundPosition || "center",
    color: s.textColor || design.text || "#0F172A",
    textAlign: s.textAlign || "left",
    borderRadius: s.borderRadius ? `${s.borderRadius}px` : undefined,
    paddingTop: s.paddingTop != null ? `${s.paddingTop}px` : undefined,
    paddingBottom: s.paddingBottom != null ? `${s.paddingBottom}px` : undefined,
    minHeight: s.minHeight ? `${s.minHeight}px` : undefined
  };
};

export const Container = ({ children, width = "wide", className = "" }) => (
  <div className={`mx-auto w-full px-5 sm:px-8 ${width === "full" ? "max-w-none" : width === "compact" ? "max-w-4xl" : "max-w-7xl"} ${className}`}>
    {children}
  </div>
);

export function SmartLink({ href = "#", children, className = "", style, onClick, inert = false }) {
  const nav = useContext(NavContext);
  // In the studio, cards/buttons that hold editable texts render as plain blocks.
  if (inert) return <div className={className} style={style}>{children}</div>;
  if (!onClick && nav && (href === "/" || String(href || "").startsWith("#"))) {
    return (
      <a href={href} className={className} style={style}
        onClick={(e) => { if (nav.navigate(href)) e.preventDefault(); }}>
        {children}
      </a>
    );
  }
  if (onClick) {
    return (
      <button type="button" onClick={onClick} className={className} style={style}>
        {children}
      </button>
    );
  }
  if (href && href.startsWith("/")) {
    return <Link to={href} className={className} style={style}>{children}</Link>;
  }
  return <a href={href || "#"} className={className} style={style}>{children}</a>;
}

// ── In-page navigation for menu links ─────────────────────────────────────────
// Menu destinations look like "/", "#<page id>", "#page-<id>", "#<section id>" or a
// friendly name ("#features", "#pricing", "#contact", "#about"). The renderer resolves
// them to a page and section, switches page if needed and scrolls there.
const NavContext = createContext(null);
const SECTION_ALIASES = {
  home: ["hero"], top: ["hero"], about: ["text", "imageText"], services: ["features"], features: ["features"],
  modules: ["features"], pricing: ["pricing"], plans: ["pricing"], contact: ["form", "cta"], faq: ["faq"],
  testimonials: ["testimonials"], reviews: ["testimonials"], gallery: ["gallery"], video: ["video"],
};

export function resolveNavTarget(pages = [], currentPageId, dest) {
  const raw = String(dest || "").trim();
  if (raw === "/" || raw === "#" || raw === "") return { pageId: pages[0]?.id, sectionId: null };
  if (!raw.startsWith("#")) return null;
  const key = raw.slice(1).replace(/^page-/, "");
  const page = pages.find((pg) => pg.id === key || (pg.slug && pg.slug.replace(/^\//, "") === key));
  if (page) return { pageId: page.id, sectionId: null };
  const id = key.replace(/^section-/, "");
  const ordered = [...pages.filter((pg) => pg.id === currentPageId), ...pages.filter((pg) => pg.id !== currentPageId)];
  for (const pg of ordered) {
    const byId = (pg.sections || []).find((x) => x.id === id && x.visible !== false);
    if (byId) return { pageId: pg.id, sectionId: byId.id };
  }
  const types = SECTION_ALIASES[id.toLowerCase()] || [id];
  for (const pg of ordered) {
    const byType = (pg.sections || []).find((x) => types.includes(x.type) && x.visible !== false);
    if (byType) return { pageId: pg.id, sectionId: byType.id };
  }
  return { pageId: currentPageId, sectionId: null };
}

// Per-section text formatting (section.textStyles[fieldKey]) and editor callbacks.
const SectionTextContext = createContext({ styles: {} });
const EditorActionsContext = createContext({});

/** True when a text was hidden or deleted (so its wrapper can be left out on the live site). */
export const isTextHidden = (section, key) => !!section?.textStyles?.[key]?.hidden;

/**
 * Any text on the page. On the live site it renders with its saved formatting (font,
 * size, colour…) or not at all when hidden/deleted. In the studio it is clickable, and
 * hovering shows Edit · Hide/Show · Delete (and Remove item for list items).
 */
function DirectEditableText({
  tag: Tag = "span",
  text,
  fieldKey,
  sectionId,
  placeholder = "Click to edit text",
  className = "",
  style = {},
  editor = false,
  onEditText,
  children,
  multiline = false,
}) {
  const { styles = {}, sectionId: ctxSection } = useContext(SectionTextContext);
  const { onTextAction } = useContext(EditorActionsContext);
  const sid = sectionId || ctxSection;
  const saved = styles[fieldKey] || null;
  useEffect(() => { if (saved?.font) ensureFonts([saved.font]); }, [saved?.font]);
  const css = { ...style, ...textStyleCss(saved), ...(multiline ? { whiteSpace: "pre-wrap" } : {}) };
  const hidden = !!saved?.hidden;
  const content = children || text;

  if (!editor || !onEditText) {
    if (hidden) return null;
    return <Tag className={className} style={css}>{content || null}</Tag>;
  }

  const stop = (e) => { e.preventDefault(); e.stopPropagation(); };
  const itemRef = /^(items|ecosystem):(\d+):/.exec(fieldKey || "");
  const act = (action) => (e) => { stop(e); onTextAction?.(sid, fieldKey, action); };
  return (
    <Tag
      className={`${className} group/txt relative cursor-text rounded px-1 transition hover:outline-dashed hover:outline-2 hover:outline-blue-400 ${hidden ? "opacity-40 outline-dashed outline-1 outline-slate-400" : ""}`}
      style={css}
      title={hidden ? "Hidden on the website — click to edit or show it again" : "Click to edit this text"}
      onClick={(e) => { stop(e); onEditText(sid, fieldKey, text ?? ""); }}
    >
      {hidden && <span className="mr-1 rounded bg-slate-700 px-1 py-px align-middle text-[9px] font-bold uppercase tracking-wider text-white not-italic" style={{ fontFamily: "Inter, sans-serif", fontSize: 9, textDecoration: "none" }}>Hidden</span>}
      {content || <span className="opacity-40 italic">{placeholder}</span>}
      {onTextAction && (
        // The transparent bottom padding bridges the gap so the toolbar stays open on the way up.
        <span className="absolute bottom-full left-0 z-40 hidden pb-1 group-hover/txt:block" onClick={stop}>
        <span
          className="inline-flex items-center gap-0.5 whitespace-nowrap rounded-lg border border-slate-200 bg-white p-0.5 text-slate-600 shadow-lg"
          style={{ fontFamily: "Inter, sans-serif", fontSize: 11, fontWeight: 600, fontStyle: "normal", textDecoration: "none", textTransform: "none", letterSpacing: 0, lineHeight: 1.2, color: "#475569", textAlign: "left" }}
        >
          <button type="button" title="Edit text & formatting" onClick={(e) => { stop(e); onEditText(sid, fieldKey, text ?? ""); }} className="rounded-md p-1 hover:bg-blue-50 hover:text-blue-700"><Pencil size={12} /></button>
          <button type="button" title={hidden ? "Show on website" : "Hide on website"} onClick={act(hidden ? "show" : "hide")} className="rounded-md p-1 hover:bg-slate-100">{hidden ? <Eye size={12} /> : <EyeOff size={12} />}</button>
          <button type="button" title="Delete this text" onClick={act("delete")} className="rounded-md p-1 hover:bg-red-50 hover:text-red-600"><Trash2 size={12} /></button>
          {itemRef && <button type="button" title="Remove this whole item" onClick={act("removeItem")} className="rounded-md p-1 hover:bg-red-50 hover:text-red-600"><X size={12} /></button>}
        </span>
        </span>
      )}
    </Tag>
  );
}

/**
 * An image that never shows the browser's broken-image icon: if the address fails it
 * tries `fallback`, and if that fails too it renders `placeholder` (or nothing).
 */
export function SafeImg({ src, fallback, placeholder = null, ...rest }) {
  const [stage, setStage] = useState(0); // 0 = src, 1 = fallback, 2 = gave up
  useEffect(() => { setStage(0); }, [src]);
  const current = stage === 0 ? src : stage === 1 ? fallback : null;
  if (!current) return placeholder;
  return (
    <img
      {...rest}
      src={lighter(current)}
      onError={() => setStage((s) => (s === 0 && fallback && fallback !== src ? 1 : 2))}
    />
  );
}

/** Short alias used for list items and other small texts. */
const T = (props) => <DirectEditableText tag="span" {...props} />;

function Header({ builder, identity, editor, onSelectHeader, onEditImage, onEditText }) {
  const d = builder.global?.design || {};
  const h = builder.global?.header || {};
  const logoUrl = identity?.logo_url || builder.global?.identity?.logoUrl || "/onenexa-logo.png";
  const siteName = identity?.site_name || builder.global?.identity?.siteName || "ONENEXA";
  const tagline = identity?.site_tagline || builder.global?.identity?.tagline || "One platform for modern business operations.";

  // Menu items: Use custom header menu items if provided; otherwise fallback to visible pages
  const menuItems = Array.isArray(h.items) && h.items.length > 0
    ? h.items
    : (builder.pages || []).filter((p) => p.visible !== false).map((p) => ({
        label: p.name,
        destination: p.id === "home" ? "/" : `#page-${p.id}`
      }));

  const [menuOpen, setMenuOpen] = useState(false);   // phones and small tablets: the menu opens under the header
  // New customers apply at /onboard. Left out when the saved menu already links there.
  const showOnboarding = !menuItems.slice(0, 7).some((it) => /^\/onboard/.test(String(it?.destination || "")));
  const contactAt = menuItems.slice(0, 7).findIndex((it) => /contact/i.test(String(it?.label || "")));

  return (
    <SectionTextContext.Provider value={{ styles: h.textStyles || {}, sectionId: "header" }}>
    <header
      className={`${h.sticky ? "sticky top-0" : "relative"} z-40 border-b border-slate-200/80 bg-white/95 shadow-[0_1px_18px_rgba(15,23,42,.04)] backdrop-blur-xl ${
        editor ? "cursor-pointer transition hover:border-blue-400" : ""
      }`}
      onClick={(e) => {
        if (editor && onSelectHeader) {
          e.stopPropagation();
          onSelectHeader();
        }
      }}
    >
      <Container width={d.width || "wide"} className="flex min-h-[78px] items-center gap-5 lg:gap-3 xl:gap-5">
        <div className="flex min-w-0 flex-1 items-center gap-3 lg:max-w-[340px] lg:flex-none">
          {h.logo !== false && (
            <div
              className={`relative shrink-0 ${editor ? "group cursor-pointer" : ""}`}
              onClick={(e) => {
                if (editor && onEditImage) {
                  e.stopPropagation();
                  onEditImage("header", "logo", logoUrl);
                }
              }}
            >
              <SafeImg
                src={logoUrl}
                fallback="/onenexa-logo.png"
                alt={siteName}
                className="h-11 w-auto max-w-[190px] object-contain transition group-hover:opacity-80"
                placeholder={<span className="text-lg font-extrabold tracking-tight text-slate-900">{siteName}</span>}
              />
              {editor && (
                <span className="absolute -bottom-1 -right-1 hidden rounded-full bg-blue-600 p-1 text-white shadow group-hover:block">
                  <ImageIcon size={10} />
                </span>
              )}
            </div>
          )}
          {/* on a phone the logo already carries the name */}
          <div className={`min-w-0 ${h.logo !== false ? "hidden tablet:block lg:hidden min-[1200px]:block" : ""}`}>
            <div className="truncate text-lg font-extrabold tracking-tight text-slate-900"><T text={siteName} fieldKey="siteName" sectionId="header" editor={editor} onEditText={onEditText} /></div>
            <div className="hidden truncate text-xs text-slate-500 sm:block"><T text={tagline} fieldKey="tagline" sectionId="header" editor={editor} onEditText={onEditText} /></div>
          </div>
        </div>

        <nav className="hidden min-w-0 flex-1 items-center justify-center gap-1 lg:flex">
          <div className="flex min-w-0 max-w-[min(62vw,720px)] items-center gap-1">
            {menuItems.slice(0, 7).map((item, idx) => (
              <React.Fragment key={idx}>
              <SmartLink
                key={idx}
                inert={!!editor}
                href={item.destination || "#"}
                className="max-w-[150px] truncate whitespace-nowrap rounded-lg px-3 py-2 text-sm font-semibold text-slate-600 hover:bg-slate-100 hover:text-slate-950 lg:px-2 xl:px-3"
              >
                <T text={item.label} fieldKey={`nav:${idx}`} sectionId="header" editor={editor} onEditText={onEditText} />
              </SmartLink>
              {/* "Download" right after "Contact" (or at the end when there is no Contact item) */}
              {(contactAt === idx) ? <DownloadMenu inert={!!editor} /> : null}
              </React.Fragment>
            ))}
            {contactAt === -1 ? <DownloadMenu inert={!!editor} /> : null}
          </div>
        </nav>

        {showOnboarding && (
          <SmartLink href="/onboard" inert={!!editor}
            className="hidden shrink-0 whitespace-nowrap rounded-xl border border-slate-300 bg-white px-5 py-3 text-sm font-bold text-slate-800 transition hover:border-slate-400 hover:bg-slate-50 tablet:block">
            Onboarding
          </SmartLink>
        )}
        {h.showLogin !== false && (
          <SmartLink
            href={h.buttonHref || "/login"}
            inert={!!editor}
            className="shrink-0 rounded-xl px-5 py-3 text-sm font-bold text-white shadow-[0_10px_24px_rgba(16,42,86,.2)] transition hover:-translate-y-0.5"
            style={{ background: d.primary || "#102A56" }}
          >
            <T text={h.buttonText || h.loginText || "Sign in"} fieldKey="button" sectionId="header" editor={editor} onEditText={onEditText} />
          </SmartLink>
        )}
        <button type="button" aria-label={menuOpen ? "Close menu" : "Open menu"} aria-expanded={menuOpen}
          onClick={(e) => { e.stopPropagation(); setMenuOpen((v) => !v); }}
          className="flex h-11 w-11 shrink-0 items-center justify-center rounded-lg border border-slate-200 text-slate-700 lg:hidden">
          {menuOpen ? <X size={20} /> : <Menu size={20} />}
        </button>
      </Container>
      {menuOpen && (
        <div role="navigation" aria-label="Menu" className="border-t border-slate-200 bg-white px-4 py-2 lg:hidden" onClick={() => setMenuOpen(false)}>
          {showOnboarding && <SmartLink href="/onboard" inert={!!editor} className="mb-1 block min-h-[44px] rounded-lg bg-blue-50 px-3 py-3 text-base font-bold text-[#102f62] hover:bg-blue-100 tablet:hidden">Onboarding</SmartLink>}
          {menuItems.slice(0, 7).map((item, idx) => (
            <SmartLink key={idx} inert={!!editor} href={item.destination || "#"} className="block min-h-[44px] rounded-lg px-3 py-3 text-base font-semibold text-slate-700 hover:bg-slate-100">{item.label}</SmartLink>
          ))}
          <div onClick={(e) => e.stopPropagation()}><DownloadMenu inert={!!editor} className="py-1" /></div>
        </div>
      )}
    </header>
    </SectionTextContext.Provider>
  );
}

// The apps of the suite, shown one by one in the hero. The hero's description and its
// "Explore …" button follow the app on screen.
export const HERO_MODULES = [
  { key: "taskosphere", name: "Task Management", logo: "/logo-transparent.png", route: "/dashboard",
    description: "Assign, track and finish work on time: projects, tasks, reminders, attendance and team visibility in one place." },
  { key: "finix", name: "Finix", logo: "/finix-logo.png", route: "/finix-dashboard",
    description: "AI-powered accounting for India: invoicing, purchases, banking, GST and TDS, with books that post themselves." },
  { key: "compligenie", name: "CompliGenie", logo: "/compligenie-logo.png", route: "/compliance-dashboard",
    description: "Never miss a due date: GST, ROC, income tax and trademark compliance tracked for every client." },
  { key: "clientsync", name: "ClientSync", logo: "/clientsync-logo-light.png", route: "/records-dashboard",
    description: "Every client record in one place: KYC, documents, DSC register, passwords and approvals." },
  { key: "leadsense", name: "LeadSense", logo: "/leadsense-logo.png", route: "/client-proposals-dashboard",
    description: "Turn enquiries into clients: lead pipeline, follow-ups, quotations and proposals." },
  { key: "engagex", name: "EngageX", logo: "/engagex/engagex-logo-light.png", route: "/engagex",
    description: "Reach clients at scale: email and WhatsApp campaigns with safe sending, tracking and replies." },
  { key: "people", name: "People Matrix", logo: "/people-matrix-logo.png", route: "/people-matrix",
    description: "Your team, organised: attendance, leave, payroll, recruitment and performance." },
  { key: "aiweave", name: "AIWeave", logo: "/aiweave-logo-lite.png", route: "/aiweave",
    description: "AI that reads your documents and does the busywork: extraction, drafting and smart assistance." },
  { key: "meetrix", name: "Meetrix", logo: "/meetrix/meetrix-logo.png", route: "/meetrix",
    description: "Speak and it is done: live transcription, meeting minutes, tasks and leads, with a voice that learns your terms." },
];

export const SHOW_SLIDE_EVENT = "website:show-slide";

/** The slides a hero shows: its own list when edited, otherwise the default apps. */
export function heroSlides(data) {
  const list = Array.isArray(data?.modules) && data.modules.length ? data.modules : HERO_MODULES;
  return list.filter((m) => m && m.visible !== false);
}

function useReducedMotion() {
  const [reduced, setReduced] = useState(false);
  useEffect(() => {
    const mq = typeof window !== "undefined" && window.matchMedia ? window.matchMedia("(prefers-reduced-motion: reduce)") : null;
    if (!mq) return undefined;
    setReduced(mq.matches);
    const on = (e) => setReduced(e.matches);
    mq.addEventListener?.("change", on);
    return () => mq.removeEventListener?.("change", on);
  }, []);
  return reduced;
}

function ModuleSlider({ modules, index, onChange, dark, paused, onPause, editor, onEditSlide, onEditTextForSlides }) {
  const go = (step) => onChange((index + step + modules.length) % modules.length);
  return (
    <div
      className={`group relative w-full overflow-hidden rounded-3xl border bg-white shadow-2xl ${dark ? "border-white/10" : "border-slate-200"}`}
      onMouseEnter={() => onPause(true)}
      onMouseLeave={() => onPause(false)}
      onFocus={() => onPause(true)}
      onBlur={() => onPause(false)}
      aria-roledescription="carousel"
      aria-label="Apps in the suite"
    >
      <div className="relative h-[320px] sm:h-[360px]">
        {modules.map((m, i) => (
          <div
            key={m.key}
            aria-hidden={i !== index}
            className={`absolute inset-0 flex flex-col items-center justify-center gap-5 px-10 transition-all duration-700 ease-out ${
              i === index ? "opacity-100 translate-x-0" : i < index ? "pointer-events-none opacity-0 -translate-x-8" : "pointer-events-none opacity-0 translate-x-8"
            }`}
          >
            {m.logo ? (
              <SafeImg src={m.logo} alt={m.name} placeholder={<span className="text-2xl font-black text-slate-700">{m.name}</span>} className={`max-h-[150px] max-w-[85%] object-contain mix-blend-multiply ${editor ? "cursor-pointer" : ""}`}
                loading={i === 0 ? "eager" : "lazy"}
                onClick={editor && onEditSlide ? (e) => { e.stopPropagation(); onEditSlide(i, "logo"); } : undefined} />
            ) : (
              <button type="button" onClick={editor && onEditSlide ? (e) => { e.stopPropagation(); onEditSlide(i, "logo"); } : undefined}
                className="flex h-32 w-56 flex-col items-center justify-center gap-2 rounded-2xl border-2 border-dashed border-slate-300 text-xs font-semibold text-slate-400">
                <ImageIcon size={22} />{editor ? "Click to add this app's logo" : m.name}
              </button>
            )}
            <span className="rounded-full bg-slate-100 px-3 py-1 text-[11px] font-bold uppercase tracking-[.16em] text-slate-500">
              <T text={m.name} fieldKey={`slide:${m.key}:name`} editor={editor} onEditText={onEditSlide ? onEditTextForSlides : undefined} />
            </span>
            {editor && (
              <span className="absolute right-3 top-3 hidden items-center gap-1 rounded-lg bg-blue-600/90 px-2.5 py-1 text-xs font-semibold text-white shadow group-hover:inline-flex">
                <ImageIcon size={12} /> Click the logo to replace
              </span>
            )}
          </div>
        ))}
      </div>
      <button type="button" aria-label="Previous app" onClick={() => go(-1)}
        className="absolute left-3 top-1/2 -translate-y-1/2 rounded-full border border-slate-200 bg-white/90 p-2 text-slate-600 opacity-0 shadow transition hover:text-slate-900 focus:opacity-100 group-hover:opacity-100">
        <ChevronLeft size={18} />
      </button>
      <button type="button" aria-label="Next app" onClick={() => go(1)}
        className="absolute right-3 top-1/2 -translate-y-1/2 rounded-full border border-slate-200 bg-white/90 p-2 text-slate-600 opacity-0 shadow transition hover:text-slate-900 focus:opacity-100 group-hover:opacity-100">
        <ChevronRight size={18} />
      </button>
      <div className="absolute inset-x-0 bottom-4 flex items-center justify-center gap-2">
        {modules.map((m, i) => (
          <button key={m.key} type="button" aria-label={`Show ${m.name}`} aria-current={i === index}
            onClick={() => onChange(i)}
            className={`h-2 rounded-full transition-all ${i === index ? "w-7 bg-slate-800" : "w-2 bg-slate-300 hover:bg-slate-400"}`} />
        ))}
      </div>
      {!paused && (
        <div key={index} className="absolute inset-x-0 top-0 h-0.5 origin-left bg-slate-800/70" style={{ animation: "heroSlideTimer 4.5s linear forwards" }} />
      )}
      <style>{"@keyframes heroSlideTimer{from{transform:scaleX(0)}to{transform:scaleX(1)}}"}</style>
    </div>
  );
}

function Hero({ section, global, editor, onEditText, onEditImage, onEditButton }) {
  const d = section.data || {};
  const design = global.design || {};
  const dark = d.theme !== "light";
  const bg = d.backgroundColor || (dark ? `linear-gradient(135deg, ${design.primary || "#0D3B66"} 0%, #102A43 58%, #061827 100%)` : "#f8fafc");
  const align = d.contentAlign || "left";
  // The hero image is a slider of the suite's apps (Website Studio → Hero → App slider; off
  // with data.moduleSlider = false). The description and the main button follow the slide.
  // In the editor it does not auto-advance, so the owner can edit the slide on screen.
  const modules = heroSlides(d);
  const slider = d.moduleSlider !== false && modules.length > 0;
  const [slide, setSlide] = useState(0);
  const [paused, setPaused] = useState(false);
  const reducedMotion = useReducedMotion();
  const intervalMs = Math.min(Math.max(Number(d.slideInterval) || 4.5, 2), 20) * 1000;
  useEffect(() => {
    if (!slider || editor || paused || reducedMotion || modules.length < 2) return undefined;
    const id = window.setTimeout(() => setSlide((i) => (i + 1) % modules.length), intervalMs);
    return () => window.clearTimeout(id);
  }, [slider, editor, paused, reducedMotion, slide, modules.length, intervalMs]);
  useEffect(() => {
    if (!editor) return undefined;
    const show = (e) => {
      if (e.detail?.sectionId !== section.id) return;
      const visibleIndex = modules.findIndex((m) => m.key === e.detail.key);
      if (visibleIndex >= 0) setSlide(visibleIndex);
    };
    window.addEventListener(SHOW_SLIDE_EVENT, show);
    return () => window.removeEventListener(SHOW_SLIDE_EVENT, show);
  }, [editor, section.id, modules]);
  const current = slider ? modules[slide % modules.length] : null;
  const subtitle = current ? (current.description || d.subtitle) : d.subtitle;
  const primaryText = current ? (current.buttonText || `Explore ${current.name}`) : d.primaryText;
  const primaryHref = current ? (current.route || d.primaryHref) : d.primaryHref;
  const editSlide = (i, field) => onEditImage && field === "logo"
    ? onEditImage(section.id, `slide:${modules[i].key}:logo`, modules[i].logo)
    : onEditText && onEditText(section.id, `slide:${modules[i].key}:${field}`, modules[i][field] || "");

  return (
    <section id={`section-${section.id}`} style={{ ...sectionStyle(section, design), background: bg, color: dark ? "#fff" : design.text }}>
      <Container width={design.width || "wide"} className="grid min-h-[520px] items-center gap-12 py-16 lg:grid-cols-[1.05fr_.95fr] lg:py-24">
        <div className={`${align === "center" ? "text-center" : "text-left"} min-w-0`}>
          {d.badge && (editor || !isTextHidden(section, "badge")) && (
            <div className={`mb-6 inline-flex max-w-full items-center rounded-full border px-3.5 py-1.5 text-[11px] font-bold uppercase tracking-[.14em] ${dark ? "border-white/15 bg-white/10 text-white/90" : "border-slate-200 bg-white text-slate-600"}`}>
              <DirectEditableText tag="span" text={d.badge} fieldKey="badge" sectionId={section.id} editor={editor} onEditText={onEditText} />
            </div>
          )}
          <h1 className="break-words text-4xl font-black leading-[1.03] tracking-[-.045em] sm:text-5xl lg:text-6xl xl:text-7xl">
            <DirectEditableText tag="span" text={d.title || "Your headline"} fieldKey="title" sectionId={section.id} editor={editor} onEditText={onEditText} />
          </h1>
          {subtitle && (
            <p aria-live="polite" className={`mt-6 min-h-[3.5rem] max-w-2xl text-base leading-7 sm:text-lg ${dark ? "text-white/75" : "text-slate-600"} ${align === "center" ? "mx-auto" : ""}`}>
              {current ? (
                <span key={current.key} className="inline-block animate-[heroFade_.5s_ease-out]">
                  <T text={subtitle} fieldKey={`slide:${current.key}:description`} editor={editor} onEditText={onEditText} />
                </span>
              ) : (
                <DirectEditableText tag="span" text={d.subtitle} fieldKey="subtitle" sectionId={section.id} editor={editor} onEditText={onEditText} />
              )}
              <style>{"@keyframes heroFade{from{opacity:0;transform:translateY(4px)}to{opacity:1;transform:none}}"}</style>
            </p>
          )}
          <div className={`mt-8 flex flex-wrap gap-3 ${align === "center" ? "justify-center" : "justify-start"}`}>
            {primaryText && (
              <SmartLink
                href={primaryHref || "#"}
                onClick={editor && onEditButton ? () => (current ? editSlide(slide % modules.length, "buttonText") : onEditButton(section.id, "primary")) : undefined}
                className="rounded-xl px-6 py-3.5 text-sm font-bold text-white shadow-lg transition hover:scale-[1.02]"
                style={{ background: design.accent || "#1FAF5A" }}
              >
                {primaryText}
                <ArrowRight size={16} className="ml-2 inline" />
              </SmartLink>
            )}
            {d.secondaryText && (
              <SmartLink
                href={d.secondaryHref || "/login"}
                onClick={editor && onEditButton ? () => onEditButton(section.id, "secondary") : undefined}
                className={`rounded-xl border px-6 py-3.5 text-sm font-bold transition hover:scale-[1.02] ${dark ? "border-white/20 bg-white/10 text-white" : "border-slate-300 bg-white text-slate-800"}`}
              >
                {d.secondaryText}
              </SmartLink>
            )}
          </div>
        </div>
        <div className={`relative flex min-h-[300px] items-center justify-center ${d.imagePosition === "left" ? "order-first lg:order-first" : ""}`}>
          {slider ? (
            <ModuleSlider modules={modules} index={slide % modules.length} onChange={setSlide} dark={dark}
              paused={paused || reducedMotion || !!editor} onPause={setPaused} editor={editor} onEditSlide={editSlide} onEditTextForSlides={onEditText} />
          ) : (
          <div
            className={`group relative flex w-full min-h-[300px] items-center justify-center overflow-hidden rounded-3xl border p-5 shadow-2xl ${
              dark ? "border-white/10 bg-white/10" : "border-slate-200 bg-white"
            } ${editor ? "cursor-pointer" : ""}`}
            onClick={(e) => {
              if (editor && onEditImage) {
                e.stopPropagation();
                onEditImage(section.id, "image", d.image);
              }
            }}
          >
            {d.image ? (
              <SafeImg src={d.image} alt="" placeholder={<ImageIcon size={28} className="opacity-50" />} className="max-h-[340px] max-w-full object-contain transition group-hover:scale-105" />
            ) : (
              <div className="flex flex-col items-center gap-2 text-sm opacity-60">
                <ImageIcon size={24} />
                <span>Click to add a hero image</span>
              </div>
            )}
            {editor && (
              <span className="absolute right-3 top-3 hidden rounded-lg bg-blue-600/90 px-2.5 py-1 text-xs font-semibold text-white shadow group-hover:inline-flex items-center gap-1">
                <ImageIcon size={12} /> Replace Image
              </span>
            )}
          </div>
          )}
        </div>
      </Container>
    </section>
  );
}

export const DEFAULT_ECOSYSTEM = [
  { name: "ONENEXA", logo: "/onenexa-logo.png", description: "Connected business platform", wide: true },
  { name: "Taskosphere", logo: "/logo-transparent.png", description: "Work & task management" },
  { name: "Finix", logo: "/finix-logo.png", description: "Finance & accounting" },
  { name: "People Matrix", logo: "/people-matrix-logo.png", description: "People & HRMS" },
  { name: "CompliGenie", logo: "/compligenie-logo.png", description: "Compliance & GST" },
  { name: "LeadSense", logo: "/leadsense-logo.png", description: "Leads & growth" },
  { name: "Meetrix", logo: "/meetrix/meetrix-logo.png", description: "Meetings & voice" },
  { name: "ClientSync", logo: "/clientsync-logo-light.png", description: "Clients & documents" },
  { name: "AIWeave", logo: "/aiweave-logo-lite.png", description: "AI workspace" },
  { name: "EngageX", logo: "/engagex/engagex-logo-light.png", description: "WhatsApp & email campaigns" },
  { name: "DocMatic", logo: "/docmatic-logo-light.webp", description: "PDF & Office tools" },
  { name: "ChatPilot", logo: "/chatpilot-logo.webp", description: "Automatic WhatsApp replies" },
  { name: "WorkBox", logo: "/workbox-logo.png", description: "Add work from WhatsApp" },
];

// The standard strip before DocMatic, ChatPilot and WorkBox joined it. A website that saved exactly these tiles never
// changed them, so it gets the new standard strip; a strip someone edited stays as they made it.
// The public page says "Task Management" for Taskosphere (WebsiteHome.jsx), Website Studio keeps the saved name.
const FORMER_ECOSYSTEM = /^(Taskosphere|Task Management)\|Finix\|People Matrix\|CompliGenie\|LeadSense\|Meetrix\|ONENEXA$/i;

/** The strip's tiles: the website's own when edited, otherwise the standard ones. */
export function ecosystemTiles(data) {
  const own = data?.ecosystem;
  if (!Array.isArray(own) || FORMER_ECOSYSTEM.test(own.map((m) => String(m?.name || "").trim()).join("|"))) return DEFAULT_ECOSYSTEM;
  return own;
}

// The "Integrated Platform Ecosystem" strip in the features section. Its tiles live in
// section.data.ecosystem (defaults above until edited): name, description and logo are
// editable on the page, tiles can be added/removed, and the whole strip can be hidden.
function ModuleLogoScroller({ section, d = {}, editor, onEditText, onEditImage }) {
  const { onTextAction } = useContext(EditorActionsContext);
  const modules = ecosystemTiles(d);
  return (
    <div className="relative my-8 rounded-2xl border border-slate-200 bg-slate-50/70 p-5">
      {editor && onTextAction && (
        <button type="button" onClick={(e) => { e.stopPropagation(); onTextAction(section.id, "showEcosystem", "toggleEcosystem"); }}
          className="absolute right-3 top-3 z-10 inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-2 py-1 text-[11px] font-semibold text-slate-600 shadow-sm hover:bg-slate-50">
          <EyeOff size={12} /> Hide strip
        </button>
      )}
      <div className="mb-4 flex flex-col gap-1 tablet:flex-row tablet:items-center tablet:justify-between">
        <p className="text-[10px] font-bold uppercase tracking-[.18em] text-slate-400"><T text={d.ecosystemTitle ?? "Integrated Platform Ecosystem"} fieldKey="ecosystemTitle" editor={editor} onEditText={onEditText} /></p>
        <p className={`text-xs text-slate-500 ${editor ? "sm:mr-24" : ""}`}><T text={d.ecosystemText ?? "Connected modules for operations, finance, people and compliance."} fieldKey="ecosystemText" editor={editor} onEditText={onEditText} /></p>
      </div>
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-3">
        {modules.map((module, i) => (
          <div key={i} className={`flex flex-col items-center gap-2 rounded-xl border border-slate-200 bg-white px-2.5 py-3 text-center shadow-sm tablet:flex-row tablet:text-left ${module.wide ? "col-span-full tablet:min-h-[104px] tablet:justify-center tablet:gap-6 tablet:px-6 tablet:py-4" : "tablet:min-h-[80px] tablet:gap-3.5 tablet:px-3.5 tablet:py-2.5"}`}>
            <div
              className={`group/logo relative flex shrink-0 items-center justify-center rounded-lg ${module.wide ? "h-[72px] w-full max-w-56" : "h-14 w-28 border border-slate-100 bg-white px-2"} ${editor ? "cursor-pointer hover:border-blue-400" : ""}`}
              title={editor ? "Click to change this logo" : undefined}
              onClick={editor && onEditImage ? (e) => { e.stopPropagation(); onEditImage(section.id, `ecosystem:${i}:logo`, module.logo); } : undefined}
            >
              <SafeImg src={module.logo} alt={module.name} className={module.wide ? "max-h-[72px] max-w-full object-contain" : "max-h-11 max-w-[98px] object-contain"} loading="lazy"
                placeholder={<ImageIcon size={18} className="text-slate-300" />} />
              {editor && <span className="absolute -bottom-1 -right-1 hidden rounded-full bg-blue-600 p-1 text-white shadow group-hover/logo:block"><ImageIcon size={9} /></span>}
            </div>
            <div className="min-w-0">
              <div className={`${module.wide ? "text-lg" : "text-xs"} font-extrabold text-slate-900`}><T text={module.name} fieldKey={`ecosystem:${i}:name`} editor={editor} onEditText={onEditText} /></div>
              <div className={`${module.wide ? "text-sm" : "text-[11px]"} text-slate-500`}><T text={module.description} fieldKey={`ecosystem:${i}:description`} editor={editor} onEditText={onEditText} /></div>
            </div>
          </div>
        ))}
        {editor && <AddItemButton sectionId={section.id} list="ecosystem" label="Add tile" small />}
      </div>
    </div>
  );
}

function EcosystemHiddenBar({ sectionId }) {
  const { onTextAction } = useContext(EditorActionsContext);
  if (!onTextAction) return null;
  return (
    <div className="my-6 flex items-center justify-between rounded-xl border border-dashed border-slate-300 px-4 py-2 text-xs text-slate-500">
      <span>The “Integrated Platform Ecosystem” strip is hidden on the website.</span>
      <button type="button" onClick={(e) => { e.stopPropagation(); onTextAction(sectionId, "showEcosystem", "toggleEcosystem"); }}
        className="inline-flex items-center gap-1 rounded-lg bg-white px-2 py-1 font-semibold text-slate-700 shadow-sm hover:bg-slate-50"><Eye size={12} /> Show strip</button>
    </div>
  );
}

/** "+ Add …" tile shown in the studio at the end of every list. */
function AddItemButton({ sectionId, list, label = "Add item", small = false }) {
  const { onTextAction } = useContext(EditorActionsContext);
  if (!onTextAction) return null;
  return (
    <button type="button" onClick={(e) => { e.stopPropagation(); onTextAction(sectionId, list, "addItem"); }}
      className={`flex items-center justify-center gap-1.5 rounded-2xl border-2 border-dashed border-blue-300 bg-blue-50/40 text-xs font-bold text-blue-700 transition hover:border-blue-500 hover:bg-blue-50 ${small ? "min-h-[80px] rounded-xl" : "min-h-[160px]"}`}>
      <Plus size={15} /> {label}
    </button>
  );
}

function Features({ section, global, editor, onEditText, onEditImage }) {
  const d = section.data || {};
  const design = global.design || {};
  return (
    <section id={`section-${section.id}`} style={sectionStyle(section, design)} className="py-20">
      <Container width={design.width || "wide"}>
        <div className="mx-auto mb-12 max-w-3xl text-center">
          <h2 className="text-3xl font-black tracking-tight sm:text-4xl">
            <DirectEditableText tag="span" text={d.heading || "Platform Features"} fieldKey="heading" sectionId={section.id} editor={editor} onEditText={onEditText} />
          </h2>
          {d.subtitle && (
            <p className="mt-4 text-base leading-7 text-slate-600">
              <DirectEditableText tag="span" text={d.subtitle} fieldKey="subtitle" sectionId={section.id} editor={editor} onEditText={onEditText} />
            </p>
          )}
        </div>
        {d.showEcosystem !== false ? (
          <ModuleLogoScroller section={section} d={d} editor={editor} onEditText={onEditText} onEditImage={onEditImage} />
        ) : editor ? (
          <EcosystemHiddenBar sectionId={section.id} />
        ) : null}
        <div className="grid gap-5 sm:grid-cols-2 lg:grid-cols-3">
          {(d.items || []).map((item, i) => (
            <SmartLink key={i} href={item.route || "#"} inert={!!editor} className="group rounded-2xl border border-slate-200 bg-white p-6 text-left shadow-sm transition hover:-translate-y-0.5 hover:shadow-lg">
              <div className="mb-5 flex h-11 w-11 items-center justify-center rounded-xl text-white shadow-sm" style={{ background: design.primary || "#0D3B66" }}>
                <Check size={19} />
              </div>
              <h3 className="text-lg font-extrabold text-slate-900"><T text={item.title} fieldKey={`items:${i}:title`} editor={editor} onEditText={onEditText} /></h3>
              <p className="mt-2 text-sm leading-6 text-slate-600"><T text={item.description} fieldKey={`items:${i}:description`} editor={editor} onEditText={onEditText} multiline /></p>
              {item.route && (
                <span className="mt-5 inline-flex items-center text-xs font-bold" style={{ color: design.primary || "#0D3B66" }}>
                  <T text={d.exploreText ?? "Explore"} fieldKey="exploreText" editor={editor} onEditText={onEditText} /> <ArrowRight size={14} className="ml-1" />
                </span>
              )}
            </SmartLink>
          ))}
          {editor && <AddItemButton sectionId={section.id} list="items" label="Add feature card" />}
        </div>
      </Container>
    </section>
  );
}

function TextSection({ section, global, editor, onEditText }) {
  const d = section.data || {};
  const design = global.design || {};
  return (
    <section id={`section-${section.id}`} style={sectionStyle(section, design)} className="py-20">
      <Container width="compact">
        <h2 className="text-3xl font-black tracking-tight sm:text-4xl">
          <DirectEditableText tag="span" text={d.heading || "Section Heading"} fieldKey="heading" sectionId={section.id} editor={editor} onEditText={onEditText} />
        </h2>
        <p className="mt-5 whitespace-pre-wrap text-base leading-8 text-slate-600">
          <DirectEditableText tag="span" text={d.body || "Write your content here."} fieldKey="body" sectionId={section.id} editor={editor} onEditText={onEditText} />
        </p>
      </Container>
    </section>
  );
}

/** The launch offer above the plans. Switched on or off in Website Studio → Pricing; ends by itself. */
function LaunchOfferStrip({ design, editor }) {
  const o = LAUNCH_OFFER;
  return (
    <aside aria-label={o.label} className="mb-8 flex flex-col gap-6 p-7 text-white sm:p-9 lg:flex-row lg:items-center lg:justify-between" style={{ background: design.primary || "#0D3B66" }}>
      <div>
        <p className="text-base font-bold">{o.label}</p>
        <p className="mt-1 flex flex-wrap items-baseline gap-x-3">
          <span className="text-5xl font-black tracking-tight">{o.price}</span>
          <span className="text-xl font-bold">{o.period}</span>
        </p>
      </div>
      <div className="text-base leading-7 lg:flex-1 lg:px-6">
        <p>{o.details}</p>
        <p className="font-bold">{o.limit}</p>
      </div>
      <SmartLink href={o.href} inert={!!editor} className="block shrink-0 rounded-xl bg-white px-8 py-3 text-center text-sm font-bold text-slate-900 shadow-sm transition hover:bg-slate-100">{o.button}</SmartLink>
    </aside>
  );
}

function Pricing({ section, global, editor, onEditText }) {
  const d = section.data || {};
  const design = global.design || {};
  return (
    <section id={`section-${section.id}`} style={sectionStyle(section, design)} className="py-20">
      <Container width={design.width || "wide"}>
        <div className="mx-auto mb-12 max-w-3xl text-center">
          <h2 className="text-3xl font-black sm:text-4xl">
            <DirectEditableText tag="span" text={d.heading || "Pricing"} fieldKey="heading" sectionId={section.id} editor={editor} onEditText={onEditText} />
          </h2>
          <p className="mt-4 text-slate-600">
            <DirectEditableText tag="span" text={d.subtitle || "Choose a package"} fieldKey="subtitle" sectionId={section.id} editor={editor} onEditText={onEditText} />
          </p>
        </div>
        {launchOfferIsOn(d) && <LaunchOfferStrip design={design} editor={editor} />}
        <div className="grid gap-6 lg:grid-cols-3">
          {(d.items || []).map((item, i) => (
            <div key={i} className={`rounded-3xl border p-7 ${item.featured ? "border-2 shadow-xl ring-2 ring-blue-500/20" : "border-slate-200 shadow-sm"}`} style={item.featured ? { borderColor: design.accent || "#1FAF5A" } : undefined}>
              <div className="flex items-center justify-between">
                <h3 className="text-lg font-extrabold"><T text={item.name} fieldKey={`items:${i}:name`} editor={editor} onEditText={onEditText} /></h3>
                {item.featured && (
                  <span className="rounded-full bg-blue-100 px-2.5 py-0.5 text-[11px] font-bold text-blue-700"><T text={item.badgeText ?? "Recommended"} fieldKey={`items:${i}:badgeText`} editor={editor} onEditText={onEditText} /></span>
                )}
              </div>
              <div className="mt-5 text-4xl font-black"><T text={item.price} fieldKey={`items:${i}:price`} editor={editor} onEditText={onEditText} /></div>
              <div className="mt-1 text-sm text-slate-500"><T text={item.period} fieldKey={`items:${i}:period`} editor={editor} onEditText={onEditText} /></div>
              <p className="mt-5 text-sm leading-6 text-slate-600"><T text={item.description} fieldKey={`items:${i}:description`} editor={editor} onEditText={onEditText} multiline /></p>
              <SmartLink href={item.href || `/onboard?plan=${encodeURIComponent(item.name || "")}`} inert={!!editor} className="mt-7 block rounded-xl px-4 py-3 text-center text-sm font-bold text-white shadow-sm transition hover:opacity-95" style={{ background: design.primary || "#0D3B66" }}>
                <T text={item.buttonText ?? "Get started"} fieldKey={`items:${i}:buttonText`} editor={editor} onEditText={onEditText} />
              </SmartLink>
            </div>
          ))}
          {editor && <AddItemButton sectionId={section.id} list="items" label="Add plan" />}
        </div>
      </Container>
    </section>
  );
}

function Cta({ section, global, editor, onEditText, onEditButton }) {
  const d = section.data || {};
  const design = global.design || {};
  return (
    <section id={`section-${section.id}`} style={{ ...sectionStyle(section, design), background: d.backgroundColor || design.primary || "#0D3B66", color: "#fff" }} className="py-16">
      <Container width="compact" className="text-center">
        <h2 className="text-3xl font-black sm:text-4xl">
          <DirectEditableText tag="span" text={d.heading || "Ready to get started?"} fieldKey="heading" sectionId={section.id} editor={editor} onEditText={onEditText} />
        </h2>
        <p className="mx-auto mt-4 max-w-2xl text-white/80">
          <DirectEditableText tag="span" text={d.text || "Take the next step today."} fieldKey="text" sectionId={section.id} editor={editor} onEditText={onEditText} />
        </p>
        <SmartLink
          href={d.href || "/login"}
          onClick={editor && onEditButton ? () => onEditButton(section.id, "button") : undefined}
          className="mt-7 inline-flex items-center rounded-xl bg-white px-6 py-3.5 text-sm font-bold shadow-lg transition hover:scale-105"
          style={{ color: design.primary || "#0D3B66" }}
        >
          {d.button || "Get started"}
          <ArrowRight size={16} className="ml-2" />
        </SmartLink>
      </Container>
    </section>
  );
}

function ImageText({ section, global, editor, onEditText, onEditImage }) {
  const d = section.data || {};
  const design = global.design || {};
  return (
    <section id={`section-${section.id}`} style={sectionStyle(section, design)} className="py-20">
      <Container width={design.width || "wide"}>
        <div className="grid items-center gap-10 lg:grid-cols-2">
          <div className={d.imageSide === "left" ? "lg:order-first" : "lg:order-last"}>
            <div
              className={`group relative overflow-hidden rounded-3xl border border-slate-200 shadow-lg ${editor ? "cursor-pointer" : ""}`}
              onClick={(e) => {
                if (editor && onEditImage) {
                  e.stopPropagation();
                  onEditImage(section.id, "image", d.image);
                }
              }}
            >
              {d.image ? (
                <SafeImg src={d.image} alt="" placeholder={<div className="flex h-64 items-center justify-center bg-slate-100 text-slate-400"><ImageIcon size={32} /></div>} className="w-full object-cover transition group-hover:scale-105" />
              ) : (
                <div className="flex h-64 items-center justify-center bg-slate-100 text-slate-400">
                  <ImageIcon size={32} />
                </div>
              )}
              {editor && (
                <span className="absolute right-3 top-3 hidden rounded-lg bg-blue-600/90 px-2.5 py-1 text-xs font-semibold text-white shadow group-hover:inline-flex items-center gap-1">
                  <ImageIcon size={12} /> Replace Image
                </span>
              )}
            </div>
          </div>
          <div>
            <h2 className="text-3xl font-black">
              <DirectEditableText tag="span" text={d.heading || "Tell your story"} fieldKey="heading" sectionId={section.id} editor={editor} onEditText={onEditText} />
            </h2>
            <p className="mt-5 whitespace-pre-wrap text-base leading-8 text-slate-600">
              <DirectEditableText tag="span" text={d.body || "Describe the image or feature."} fieldKey="body" sectionId={section.id} editor={editor} onEditText={onEditText} />
            </p>
          </div>
        </div>
      </Container>
    </section>
  );
}

function ImageSection({ section, global, editor, onEditImage }) {
  const d = section.data || {};
  const design = global.design || {};
  return (
    <section id={`section-${section.id}`} style={sectionStyle(section, design)} className="py-12">
      <Container width={design.width || "wide"}>
        <div
          className={`group relative overflow-hidden rounded-3xl shadow-lg ${editor ? "cursor-pointer" : ""}`}
          onClick={(e) => {
            if (editor && onEditImage) {
              e.stopPropagation();
              onEditImage(section.id, "image", d.image);
            }
          }}
        >
          {d.image ? (
            <SafeImg src={d.image} alt={d.alt || ""} placeholder={<div className="flex h-64 items-center justify-center bg-slate-100 text-slate-400"><ImageIcon size={32} /></div>} className="max-h-[720px] w-full object-cover" />
          ) : (
            <div className="flex h-64 items-center justify-center bg-slate-100 text-slate-400">
              <ImageIcon size={32} />
            </div>
          )}
          {editor && (
            <span className="absolute right-3 top-3 hidden rounded-lg bg-blue-600/90 px-2.5 py-1 text-xs font-semibold text-white shadow group-hover:inline-flex items-center gap-1">
              <ImageIcon size={12} /> Replace Image
            </span>
          )}
        </div>
      </Container>
    </section>
  );
}

function Gallery({ section, global, editor, onEditImage }) {
  const d = section.data || {};
  const design = global.design || {};
  const items = Array.isArray(d.items) ? d.items : [];
  return (
    <section id={`section-${section.id}`} style={sectionStyle(section, design)} className="py-16">
      <Container width={design.width || "wide"}>
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {items.map((src, i) => {
            const url = typeof src === "string" ? src : src?.url;
            return (
              <div
                key={i}
                className={`group relative aspect-[4/3] overflow-hidden rounded-2xl bg-slate-100 ${editor ? "cursor-pointer" : ""}`}
                onClick={(e) => {
                  if (editor && onEditImage) {
                    e.stopPropagation();
                    onEditImage(section.id, `gallery_${i}`, url);
                  }
                }}
              >
                {url ? (
                  <SafeImg src={url} alt="" placeholder={<div className="flex h-full items-center justify-center text-slate-400"><ImageIcon size={24} /></div>} className="h-full w-full object-cover transition group-hover:scale-105" />
                ) : (
                  <div className="flex h-full items-center justify-center text-slate-400">
                    <ImageIcon size={24} />
                  </div>
                )}
                {editor && (
                  <span className="absolute bottom-2 right-2 hidden rounded-md bg-blue-600/90 p-1.5 text-white shadow group-hover:block">
                    <ImageIcon size={14} />
                  </span>
                )}
              </div>
            );
          })}
        </div>
      </Container>
    </section>
  );
}

function VideoSection({ section, global, editor, onEditText }) {
  const d = section.data || {};
  const design = global.design || {};
  const url = d.url || d.video || "";
  const embed = url.includes("youtube.com/watch?v=")
    ? `https://www.youtube.com/embed/${url.split("v=")[1].split("&")[0]}`
    : url;
  return (
    <section id={`section-${section.id}`} style={sectionStyle(section, design)} className="py-16">
      <Container width="wide">
        <div className="aspect-video overflow-hidden rounded-3xl bg-slate-950 shadow-xl">
          {embed ? (
            <iframe title={d.title || "Video"} src={embed} className="h-full w-full" allowFullScreen />
          ) : (
            <div className="flex h-full flex-col items-center justify-center text-white/70">
              <Play size={44} />
              <p className="mt-3 text-sm">Add a YouTube, Vimeo or MP4 link in section settings</p>
            </div>
          )}
        </div>
      </Container>
    </section>
  );
}

function Testimonials({ section, global, editor, onEditText }) {
  const d = section.data || {};
  const design = global.design || {};
  return (
    <section id={`section-${section.id}`} style={sectionStyle(section, design)} className="py-20">
      <Container width="wide">
        <h2 className="mb-10 text-center text-3xl font-black">
          <DirectEditableText tag="span" text={d.heading || "What customers say"} fieldKey="heading" sectionId={section.id} editor={editor} onEditText={onEditText} />
        </h2>
        <div className="grid gap-5 md:grid-cols-2">
          {(d.items || []).map((x, i) => (
            <div key={i} className="rounded-2xl border border-slate-200 bg-white p-7 shadow-sm">
              <Quote size={22} style={{ color: design.accent || "#16C7A2" }} />
              <p className="mt-4 text-lg leading-7 text-slate-700">“<T text={x.quote} fieldKey={`items:${i}:quote`} editor={editor} onEditText={onEditText} multiline />”</p>
              <div className="mt-5 text-sm font-bold text-slate-900"><T text={x.name} fieldKey={`items:${i}:name`} editor={editor} onEditText={onEditText} /></div>
              <div className="text-xs text-slate-500"><T text={x.role} fieldKey={`items:${i}:role`} editor={editor} onEditText={onEditText} /></div>
            </div>
          ))}
          {editor && <AddItemButton sectionId={section.id} list="items" label="Add testimonial" />}
        </div>
      </Container>
    </section>
  );
}

function Faq({ section, global, editor, onEditText }) {
  const d = section.data || {};
  const design = global.design || {};
  return (
    <section id={`section-${section.id}`} style={sectionStyle(section, design)} className="py-20">
      <Container width="compact">
        <h2 className="text-3xl font-black">
          <DirectEditableText tag="span" text={d.heading || "Frequently asked questions"} fieldKey="heading" sectionId={section.id} editor={editor} onEditText={onEditText} />
        </h2>
        <div className="mt-8 divide-y divide-slate-200 rounded-2xl border border-slate-200 bg-white shadow-sm">
          {(d.items || []).map((x, i) => (
            <details key={i} open={editor ? true : undefined} className="group p-5 transition open:bg-slate-50/60">
              <summary className="cursor-pointer list-none font-bold text-slate-900">
                <T text={x.question} fieldKey={`items:${i}:question`} editor={editor} onEditText={onEditText} />
              </summary>
              <p className="mt-3 text-sm leading-6 text-slate-600"><T text={x.answer} fieldKey={`items:${i}:answer`} editor={editor} onEditText={onEditText} multiline /></p>
            </details>
          ))}
        </div>
        {editor && <div className="mt-3"><AddItemButton sectionId={section.id} list="items" label="Add question" small /></div>}
      </Container>
    </section>
  );
}

function FormSection({ section, global, editor, onEditText }) {
  const d = section.data || {};
  const design = global.design || {};
  return (
    <section id={`section-${section.id}`} style={sectionStyle(section, design)} className="py-20">
      <Container width="compact">
        <div className="rounded-3xl border border-slate-200 bg-white p-7 sm:p-9 shadow-sm">
          <h2 className="text-3xl font-black">
            <DirectEditableText tag="span" text={d.heading || "Contact us"} fieldKey="heading" sectionId={section.id} editor={editor} onEditText={onEditText} />
          </h2>
          <div className="mt-6 grid gap-4 sm:grid-cols-2">
            {d.text !== undefined || editor ? <p className="text-sm text-slate-600 sm:col-span-2"><T text={d.text ?? ""} fieldKey="text" placeholder="Add an intro line (optional)" editor={editor} onEditText={onEditText} multiline /></p> : null}
            <input className="rounded-xl border border-slate-200 px-4 py-3 text-sm outline-none focus:border-blue-500" placeholder={d.namePlaceholder || "Your name"} readOnly={editor} />
            <input className="rounded-xl border border-slate-200 px-4 py-3 text-sm outline-none focus:border-blue-500" placeholder={d.emailPlaceholder || "Email address"} readOnly={editor} />
            <textarea className="min-h-32 rounded-xl border border-slate-200 px-4 py-3 text-sm outline-none focus:border-blue-500 sm:col-span-2" placeholder={d.messagePlaceholder || "How can we help your business?"} readOnly={editor} />
            {React.createElement(editor ? "div" : "button", { type: editor ? undefined : "button", className: "rounded-xl px-5 py-3 text-center text-sm font-bold text-white sm:col-span-2 shadow-sm transition hover:opacity-95", style: { background: design.primary || "#102A56" } },
              <T text={d.submitText ?? "Send enquiry"} fieldKey="submitText" editor={editor} onEditText={onEditText} />)}
          </div>
        </div>
      </Container>
    </section>
  );
}

export function RenderSection(props) {
  const { section } = props;
  if (section.visible === false) return null;
  return (
    <SectionTextContext.Provider value={{ styles: section.textStyles || {}, sectionId: section.id }}>
      <SectionBody {...props} />
    </SectionTextContext.Provider>
  );
}

function SectionBody({ section, global, editor, onEditText, onEditImage, onEditButton }) {
  const props = { section, global, editor, onEditText, onEditImage, onEditButton };
  switch (section.type) {
    case "hero": return <Hero {...props} />;
    case "features": return <Features {...props} />;
    case "text": return <TextSection {...props} />;
    case "pricing": return <Pricing {...props} />;
    case "cta": return <Cta {...props} />;
    case "imageText": return <ImageText {...props} />;
    case "image": return <ImageSection {...props} />;
    case "gallery": return <Gallery {...props} />;
    case "video": return <VideoSection {...props} />;
    case "testimonials": return <Testimonials {...props} />;
    case "faq": return <Faq {...props} />;
    case "form": return <FormSection {...props} />;
    case "divider": return <div id={`section-${section.id}`} className="mx-auto my-8 h-px max-w-6xl bg-slate-200" />;
    default: return null;
  }
}

export default function WebsiteRenderer({
  builder,
  identity = {},
  editor = false,
  selectedSectionId = null,
  onSelectSection,
  onSelectHeader,
  onSelectFooter,
  onEditText,
  onEditImage,
  onEditButton,
  onMoveSection,
  onDuplicateSection,
  onDeleteSection,
  onToggleSectionVisibility,
  onTextAction,
}) {
  const source = builder && Array.isArray(builder.pages) ? builder : DEFAULT_BUILDER;
  const global = source.global || DEFAULT_BUILDER.global;
  // The studio decides the page while editing; visitors (and Preview) move between pages
  // with the menu.
  const [viewPageId, setViewPageId] = useState(null);
  const [pendingSection, setPendingSection] = useState(null);
  useEffect(() => { setViewPageId(null); }, [source.activePageId, editor]);
  const pageId = (!editor && viewPageId) || source.activePageId;
  const page = source.pages.find((p) => p.id === pageId && p.visible !== false) || source.pages.find((p) => p.id === source.activePageId) || source.pages[0];
  const scrollToSection = (sectionId) => {
    const el = sectionId ? document.getElementById(`section-${sectionId}`) : null;
    if (el) el.scrollIntoView({ behavior: "smooth", block: "start" });
    else (document.getElementById("website-top") || document.body).scrollIntoView({ behavior: "smooth", block: "start" });
  };
  useEffect(() => {
    if (!pendingSection) return;
    const id = window.setTimeout(() => { scrollToSection(pendingSection.sectionId); setPendingSection(null); }, 60);
    return () => window.clearTimeout(id);
  }, [pendingSection, page?.id]);
  const nav = useMemo(() => ({
    navigate: (dest) => {
      const target = resolveNavTarget(source.pages, page?.id, dest);
      if (!target) return false;
      if (target.pageId && target.pageId !== page?.id) setViewPageId(target.pageId);
      setPendingSection({ sectionId: target.sectionId, at: Date.now() });
      if (!editor && typeof window !== "undefined" && window.history?.replaceState) {
        try { window.history.replaceState(window.history.state, "", dest === "/" ? window.location.pathname : dest); } catch { /* ignore */ }
      }
      return true;
    },
  }), [source.pages, page?.id, editor]);
  // Opening the public site at /#pricing (or #<page>) goes straight there.
  useEffect(() => {
    if (editor || typeof window === "undefined" || !window.location.hash) return;
    nav.navigate(window.location.hash);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  const fontKey = useMemo(() => fontsUsedBy(source).join("|"), [source]);
  useEffect(() => { if (fontKey) ensureFonts(fontKey.split("|")); }, [fontKey]);
  const actions = useMemo(() => ({ onTextAction: editor ? onTextAction : undefined }), [editor, onTextAction]);

  if (!page) return null;

  return (
    <NavContext.Provider value={nav}>
    <EditorActionsContext.Provider value={actions}>
    <div
      id="website-top"
      className="min-h-full bg-white"
      style={{
        color: global.design?.text || "#0F172A",
        fontFamily: fontStack(global.design?.font || "Plus Jakarta Sans"),
      }}
      onClick={() => editor && onSelectSection?.(null)}
    >
      <style>{'#website-top section[id^="section-"]{scroll-margin-top:84px}'}</style>
      <Header
        builder={source}
        identity={identity}
        editor={editor}
        onSelectHeader={onSelectHeader}
        onEditImage={onEditImage}
        onEditText={onEditText}
      />

      <main>
        {(page.sections || []).map((section, idx) => {
          const isSelected = selectedSectionId === section.id;
          return (
            <div
              key={section.id}
              className={
                editor
                  ? `group relative cursor-pointer outline-offset-[-2px] transition ${
                      isSelected
                        ? "outline-2 outline-blue-600 bg-blue-500/[0.01]"
                        : "hover:outline hover:outline-1 hover:outline-blue-300"
                    }`
                  : ""
              }
              onClick={
                editor
                  ? (e) => {
                      e.stopPropagation();
                      onSelectSection?.(section.id);
                    }
                  : undefined
              }
            >
              {/* Contextual Visual Floating Toolbar for selected element */}
              {editor && isSelected && (
                <div
                  className="absolute right-4 top-4 z-30 flex items-center gap-1 rounded-xl border border-blue-200 bg-white/95 px-2 py-1.5 shadow-xl backdrop-blur-md"
                  onClick={(e) => e.stopPropagation()}
                >
                  <span className="mr-1 text-[11px] font-extrabold text-blue-700 uppercase tracking-wider">
                    {section.title || section.type}
                  </span>
                  <div className="h-4 w-px bg-slate-200" />
                  <button
                    type="button"
                    onClick={() => onMoveSection?.(section.id, -1)}
                    disabled={idx === 0}
                    className="rounded-lg p-1 text-slate-600 hover:bg-slate-100 disabled:opacity-30"
                    title="Move up"
                  >
                    <ChevronUp size={15} />
                  </button>
                  <button
                    type="button"
                    onClick={() => onMoveSection?.(section.id, 1)}
                    disabled={idx === (page.sections?.length || 1) - 1}
                    className="rounded-lg p-1 text-slate-600 hover:bg-slate-100 disabled:opacity-30"
                    title="Move down"
                  >
                    <ChevronDown size={15} />
                  </button>
                  <button
                    type="button"
                    onClick={() => onDuplicateSection?.(section.id)}
                    className="rounded-lg p-1 text-slate-600 hover:bg-slate-100"
                    title="Duplicate section"
                  >
                    <Copy size={15} />
                  </button>
                  <button
                    type="button"
                    onClick={() => onToggleSectionVisibility?.(section.id)}
                    className="rounded-lg p-1 text-slate-600 hover:bg-slate-100"
                    title={section.visible === false ? "Show section" : "Hide section"}
                  >
                    {section.visible === false ? <Eye size={15} /> : <EyeOff size={15} />}
                  </button>
                  <button
                    type="button"
                    onClick={() => onDeleteSection?.(section.id)}
                    className="rounded-lg p-1 text-red-500 hover:bg-red-50"
                    title="Remove section"
                  >
                    <Trash2 size={15} />
                  </button>
                </div>
              )}

              <RenderSection
                section={section}
                global={global}
                editor={editor}
                onEditText={onEditText}
                onEditImage={onEditImage}
                onEditButton={onEditButton}
              />
            </div>
          );
        })}
      </main>

      {global.footer?.show !== false && (
        <footer
          className={`border-t border-slate-200 bg-white py-12 ${
            editor ? "cursor-pointer transition hover:border-blue-400" : ""
          }`}
          onClick={(e) => {
            if (editor && onSelectFooter) {
              e.stopPropagation();
              onSelectFooter();
            }
          }}
        >
          <SectionTextContext.Provider value={{ styles: global.footer?.textStyles || {}, sectionId: "footer" }}>
          <Container width={global.design?.width || "wide"} className="flex flex-col gap-5 text-sm text-slate-500 sm:flex-row sm:items-center sm:justify-between">
            <div className="space-y-1">
              <div className="font-bold text-slate-800">
                <T text={global.footer?.company || identity.footer_company || identity.site_name || "ONENEXA"} fieldKey="company" editor={editor} onEditText={onEditText} />
              </div>
              <div className="text-xs text-slate-500">
                <T text={global.footer?.text ?? identity.footer_text ?? "A configurable commercial business operating system."} fieldKey="text" editor={editor} onEditText={onEditText} multiline />
              </div>
              {(global.footer?.phone || global.footer?.email || global.footer?.address) && (
                <div className="text-xs text-slate-400">
                  {global.footer?.address && <><T text={global.footer.address} fieldKey="address" editor={editor} onEditText={onEditText} />{(global.footer.phone || global.footer.email) ? " · " : ""}</>}
                  {global.footer?.phone && <><T text={global.footer.phone} fieldKey="phone" editor={editor} onEditText={onEditText} />{global.footer.email ? " · " : ""}</>}
                  {global.footer?.email && <T text={global.footer.email} fieldKey="email" editor={editor} onEditText={onEditText} />}
                </div>
              )}
            </div>
            <div className="space-y-1.5 text-xs text-slate-400">
              <LegalLinks className={editor ? "pointer-events-none" : ""} />
              <T text={global.footer?.copyright || identity.footer_copyright || "© 2026 ONENEXA. All rights reserved."} fieldKey="copyright" editor={editor} onEditText={onEditText} />
            </div>
          </Container>
          </SectionTextContext.Provider>
        </footer>
      )}
    </div>
    </EditorActionsContext.Provider>
    </NavContext.Provider>
  );
}
