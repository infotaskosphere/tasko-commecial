import React, { useEffect, useMemo, useRef, useState } from "react";
import {
  AlignCenter, AlignJustify, AlignLeft, AlignRight, Bold, Check, ChevronDown, Eraser, Eye, EyeOff,
  Highlighter, Italic, Search, Strikethrough, Trash2, Type, Underline,
} from "lucide-react";
import { PopupHeader } from "@/components/ui/popup-header";
import { ensureFonts, findFont, fontStack, FONT_SIZES, LINE_SPACINGS, OFFICE_FONTS, textStyleCss, WEB_FONTS } from "./fonts";

const FIELD_NAMES = {
  title: "Heading", heading: "Heading", subtitle: "Description", body: "Text", text: "Text", badge: "Badge",
  description: "Description", buttonText: "Button text", name: "Name", button: "Button text", price: "Price",
  period: "Billing period", quote: "Quote", role: "Role", question: "Question", answer: "Answer",
  badgeText: "Badge", siteName: "Website name", tagline: "Tagline", company: "Company name", copyright: "Copyright",
  phone: "Phone", email: "Email", address: "Address", submitText: "Button text", exploreText: "Link text",
  ecosystemTitle: "Strip heading", ecosystemText: "Strip text",
};

function describeField(sectionId, fieldKey) {
  const slide = /^slide:([^:]+):(.+)$/.exec(fieldKey || "");
  if (slide) return `${FIELD_NAMES[slide[2]] || slide[2]} of the "${slide[1]}" slide`;
  const item = /^items:(\d+):(.+)$/.exec(fieldKey || "");
  if (item) return `${FIELD_NAMES[item[2]] || item[2]} · item ${Number(item[1]) + 1}`;
  const nav = /^nav:(\d+)$/.exec(fieldKey || "");
  if (nav) return `Menu item ${Number(nav[1]) + 1}`;
  const where = sectionId === "header" ? "Header · " : sectionId === "footer" ? "Footer · " : "";
  return where + (FIELD_NAMES[fieldKey] || fieldKey);
}

const COLORS = [
  "#000000", "#404040", "#7F7F7F", "#FFFFFF", "#0F172A", "#102A56", "#1F6FB2", "#0EA5E9",
  "#16C7A2", "#059669", "#65A30D", "#CA8A04", "#EA580C", "#DC2626", "#BE185D", "#7C3AED",
];
const HIGHLIGHTS = ["#FEF08A", "#BBF7D0", "#BAE6FD", "#FBCFE8", "#FED7AA", "#E9D5FF"];

function IconToggle({ active, onClick, title, children }) {
  return (
    <button type="button" title={title} aria-pressed={!!active} onClick={onClick}
      className={`flex h-8 w-8 items-center justify-center rounded-md border text-slate-700 transition ${active ? "border-blue-300 bg-blue-100 text-blue-800" : "border-transparent hover:bg-slate-100"}`}>
      {children}
    </button>
  );
}

function FontPicker({ value, siteFont, onChange }) {
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState("");
  const ref = useRef(null);
  useEffect(() => {
    if (!open) return undefined;
    ensureFonts([...OFFICE_FONTS, ...WEB_FONTS].map((f) => f.name));
    const close = (e) => { if (ref.current && !ref.current.contains(e.target)) setOpen(false); };
    document.addEventListener("mousedown", close);
    return () => document.removeEventListener("mousedown", close);
  }, [open]);
  const match = (f) => !q.trim() || f.name.toLowerCase().includes(q.trim().toLowerCase());
  const Item = ({ f }) => (
    <button type="button" onClick={() => { onChange(f.name); setOpen(false); }}
      className={`flex w-full items-center justify-between rounded-md px-2.5 py-1.5 text-left text-[15px] hover:bg-blue-50 ${value === f.name ? "bg-blue-50 text-blue-800" : "text-slate-800"}`}
      style={{ fontFamily: f.stack }}>
      <span className="truncate">{f.name}</span>
      {value === f.name && <Check size={14} />}
    </button>
  );
  return (
    <div className="relative" ref={ref}>
      <button type="button" onClick={() => setOpen((o) => !o)} title="Font"
        className="flex h-8 w-48 items-center justify-between gap-1 rounded-md border border-slate-200 bg-white px-2.5 text-sm text-slate-800 hover:border-slate-300"
        style={{ fontFamily: fontStack(value || siteFont) }}>
        <span className="truncate">{value || `${siteFont || "Site font"} (default)`}</span>
        <ChevronDown size={14} className="shrink-0 text-slate-400" />
      </button>
      {open && (
        <div className="absolute left-0 top-9 z-[60] w-72 rounded-xl border border-slate-200 bg-white p-2 shadow-2xl">
          <div className="relative mb-2">
            <Search size={14} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-slate-400" />
            <input autoFocus value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search fonts…"
              className="h-8 w-full rounded-md border border-slate-200 pl-8 pr-2 text-sm outline-none focus:border-blue-400" />
          </div>
          <div className="max-h-72 overflow-y-auto pr-1">
            <button type="button" onClick={() => { onChange(""); setOpen(false); }}
              className={`w-full rounded-md px-2.5 py-1.5 text-left text-sm hover:bg-blue-50 ${!value ? "bg-blue-50 text-blue-800" : "text-slate-600"}`}>
              Default — {siteFont || "site font"}
            </button>
            <p className="mt-2 px-2.5 text-[10px] font-bold uppercase tracking-wider text-slate-400">Microsoft Office fonts</p>
            {OFFICE_FONTS.filter(match).map((f) => <Item key={f.name} f={f} />)}
            <p className="mt-2 px-2.5 text-[10px] font-bold uppercase tracking-wider text-slate-400">Web fonts</p>
            {WEB_FONTS.filter(match).map((f) => <Item key={f.name} f={f} />)}
          </div>
          <p className="mt-2 border-t border-slate-100 px-2.5 pt-2 text-[10px] leading-4 text-slate-400">
            Office fonts show exactly on computers that have them; other visitors see a matching free web font.
          </p>
        </div>
      )}
    </div>
  );
}

function ColorMenu({ icon: Icon, title, value, colors, onChange, allowNone = true }) {
  const [open, setOpen] = useState(false);
  const ref = useRef(null);
  useEffect(() => {
    if (!open) return undefined;
    const close = (e) => { if (ref.current && !ref.current.contains(e.target)) setOpen(false); };
    document.addEventListener("mousedown", close);
    return () => document.removeEventListener("mousedown", close);
  }, [open]);
  return (
    <div className="relative" ref={ref}>
      <button type="button" title={title} onClick={() => setOpen((o) => !o)}
        className="flex h-8 items-center gap-0.5 rounded-md px-1.5 text-slate-700 hover:bg-slate-100">
        <span className="flex flex-col items-center">
          <Icon size={15} />
          <span className="mt-0.5 h-1 w-4 rounded-sm border border-slate-200" style={{ background: value || "transparent" }} />
        </span>
        <ChevronDown size={12} className="text-slate-400" />
      </button>
      {open && (
        <div className="absolute left-0 top-9 z-[60] w-52 rounded-xl border border-slate-200 bg-white p-2.5 shadow-2xl">
          <div className="grid grid-cols-8 gap-1">
            {colors.map((c) => (
              <button key={c} type="button" title={c} onClick={() => { onChange(c); setOpen(false); }}
                className={`h-5 w-5 rounded border ${value?.toLowerCase() === c.toLowerCase() ? "ring-2 ring-blue-500 ring-offset-1" : "border-slate-200"}`} style={{ background: c }} />
            ))}
          </div>
          <div className="mt-2 flex items-center gap-2 border-t border-slate-100 pt-2">
            <label className="flex flex-1 cursor-pointer items-center gap-2 text-xs font-semibold text-slate-600">
              <input type="color" value={value || "#000000"} onChange={(e) => onChange(e.target.value)} className="h-6 w-8 cursor-pointer rounded border border-slate-200" />
              More colours
            </label>
            {allowNone && <button type="button" onClick={() => { onChange(""); setOpen(false); }} className="text-xs font-semibold text-slate-500 hover:text-slate-800">Automatic</button>}
          </div>
        </div>
      )}
    </div>
  );
}

export default function TextInlineModal({
  sectionId,
  fieldKey,
  initialText = "",
  initialStyle = null,
  siteFont = "",
  onSave,
  onClose,
}) {
  const [text, setText] = useState(initialText || "");
  // A deleted text (empty + hidden) comes back visible as soon as you type new text.
  const [style, setStyle] = useState(() => {
    const s = { ...(initialStyle || {}) };
    if (s.hidden && !(initialText || "").trim()) delete s.hidden;
    return s;
  });
  const set = (patch) => setStyle((prev) => ({ ...prev, ...patch }));
  const toggle = (key) => setStyle((prev) => ({ ...prev, [key]: !prev[key] }));
  useEffect(() => { if (style.font) ensureFonts([style.font]); }, [style.font]);

  const apply = (overrides = {}) => {
    onSave(sectionId, fieldKey, overrides.text ?? text, { ...style, ...overrides.style });
    onClose();
  };
  const fieldName = describeField(sectionId, fieldKey);
  const previewCss = useMemo(() => ({ fontFamily: fontStack(siteFont), ...textStyleCss({ ...style, hidden: false }) }), [style, siteFont]);
  const hasFormatting = Object.keys(style).some((k) => k !== "hidden" && style[k] !== undefined && style[k] !== "" && style[k] !== false);
  const sizeValue = style.size ? String(style.size) : "";
  const caseValue = style.transform || "";

  useEffect(() => {
    const onKey = (e) => { if (e.key === "Escape") { e.preventDefault(); onClose(); } };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/35 p-4 backdrop-blur-sm">
      <div className="flex max-h-[94vh] w-full max-w-3xl flex-col overflow-hidden rounded-3xl border border-slate-100 bg-white shadow-2xl">
        <PopupHeader icon={Type} eyebrow="Website Studio" title="Edit Text"
          subtitle={<>Editing: {fieldName} · Ctrl+Enter to apply, Esc to cancel</>} onClose={onClose} />

        {/* Ribbon */}
        <div className="flex flex-wrap items-center gap-1.5 border-b border-slate-100 bg-slate-50/80 px-5 py-2.5">
          <FontPicker value={style.font || ""} siteFont={siteFont} onChange={(font) => set({ font: font || undefined })} />
          <div className="relative">
            <input list="website-font-sizes" value={sizeValue} placeholder="Size" title="Font size (px)"
              onChange={(e) => { const v = e.target.value.replace(/[^\d]/g, ""); set({ size: v ? Math.min(Math.max(+v, 6), 200) : undefined }); }}
              className="h-8 w-[4.5rem] rounded-md border border-slate-200 bg-white px-2 text-sm outline-none focus:border-blue-400" />
            <datalist id="website-font-sizes">{FONT_SIZES.map((n) => <option key={n} value={n} />)}</datalist>
          </div>
          <button type="button" title="Increase size" onClick={() => set({ size: Math.min((Number(style.size) || 16) + 2, 200) })} className="h-8 rounded-md px-1.5 text-sm font-bold text-slate-700 hover:bg-slate-100">A<sup>+</sup></button>
          <button type="button" title="Decrease size" onClick={() => set({ size: Math.max((Number(style.size) || 16) - 2, 6) })} className="h-8 rounded-md px-1.5 text-xs font-bold text-slate-700 hover:bg-slate-100">A<sup>−</sup></button>
          <span className="mx-1 h-6 w-px bg-slate-200" />
          <IconToggle title="Bold (Ctrl+B)" active={style.bold === true} onClick={() => set({ bold: style.bold === true ? undefined : true })}><Bold size={15} /></IconToggle>
          <IconToggle title="Italic (Ctrl+I)" active={style.italic} onClick={() => toggle("italic")}><Italic size={15} /></IconToggle>
          <IconToggle title="Underline (Ctrl+U)" active={style.underline} onClick={() => toggle("underline")}><Underline size={15} /></IconToggle>
          <IconToggle title="Strikethrough" active={style.strike} onClick={() => toggle("strike")}><Strikethrough size={15} /></IconToggle>
          <ColorMenu icon={Type} title="Font colour" value={style.color} colors={COLORS} onChange={(c) => set({ color: c || undefined })} />
          <ColorMenu icon={Highlighter} title="Highlight colour" value={style.highlight} colors={HIGHLIGHTS} onChange={(c) => set({ highlight: c || undefined })} />
          <span className="mx-1 h-6 w-px bg-slate-200" />
          <IconToggle title="Align left" active={style.align === "left"} onClick={() => set({ align: style.align === "left" ? undefined : "left" })}><AlignLeft size={15} /></IconToggle>
          <IconToggle title="Centre" active={style.align === "center"} onClick={() => set({ align: style.align === "center" ? undefined : "center" })}><AlignCenter size={15} /></IconToggle>
          <IconToggle title="Align right" active={style.align === "right"} onClick={() => set({ align: style.align === "right" ? undefined : "right" })}><AlignRight size={15} /></IconToggle>
          <IconToggle title="Justify" active={style.align === "justify"} onClick={() => set({ align: style.align === "justify" ? undefined : "justify" })}><AlignJustify size={15} /></IconToggle>
          <span className="mx-1 h-6 w-px bg-slate-200" />
          <select value={caseValue} title="Change case" onChange={(e) => set({ transform: e.target.value || undefined })}
            className="h-8 rounded-md border border-slate-200 bg-white px-1.5 text-xs text-slate-700">
            <option value="">Aa  Case</option><option value="uppercase">UPPERCASE</option><option value="lowercase">lowercase</option><option value="capitalize">Capitalize Each Word</option>
          </select>
          <select value={style.lineHeight || ""} title="Line spacing" onChange={(e) => set({ lineHeight: e.target.value || undefined })}
            className="h-8 rounded-md border border-slate-200 bg-white px-1.5 text-xs text-slate-700">
            <option value="">↕ Spacing</option>{LINE_SPACINGS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
          </select>
          <select value={style.letterSpacing ?? ""} title="Character spacing" onChange={(e) => set({ letterSpacing: e.target.value === "" ? undefined : Number(e.target.value) })}
            className="h-8 rounded-md border border-slate-200 bg-white px-1.5 text-xs text-slate-700">
            <option value="">↔ Characters</option><option value="-1">Condensed</option><option value="0">Normal</option><option value="1">Expanded</option><option value="2">Wide</option><option value="4">Extra wide</option>
          </select>
          <button type="button" title="Clear all formatting" disabled={!hasFormatting}
            onClick={() => setStyle((prev) => (prev.hidden ? { hidden: true } : {}))}
            className="flex h-8 items-center gap-1 rounded-md px-2 text-xs font-semibold text-slate-600 hover:bg-slate-100 disabled:opacity-40"><Eraser size={14} /> Clear</button>
        </div>

        <div className="flex-1 space-y-4 overflow-y-auto p-6">
          <textarea
            rows={4}
            value={text}
            onChange={(e) => setText(e.target.value)}
            onKeyDown={(e) => {
              const mod = e.ctrlKey || e.metaKey;
              if (mod && e.key === "Enter") { e.preventDefault(); apply(); }
              else if (mod && e.key.toLowerCase() === "b") { e.preventDefault(); set({ bold: style.bold === true ? undefined : true }); }
              else if (mod && e.key.toLowerCase() === "i") { e.preventDefault(); toggle("italic"); }
              else if (mod && e.key.toLowerCase() === "u") { e.preventDefault(); toggle("underline"); }
            }}
            className="w-full rounded-2xl border border-slate-200 p-4 text-sm font-medium leading-relaxed text-slate-800 outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-100"
            autoFocus
          />
          <div>
            <p className="mb-1.5 text-[10px] font-bold uppercase tracking-wider text-slate-400">Preview</p>
            <div className="max-h-48 overflow-auto rounded-2xl border border-dashed border-slate-200 bg-slate-50 p-4 text-slate-900">
              <span style={{ ...previewCss, whiteSpace: "pre-wrap" }}>{text || <span className="italic text-slate-400">Empty</span>}</span>
            </div>
            {style.font && findFont(style.font) && OFFICE_FONTS.some((f) => f.name === style.font) && (
              <p className="mt-1.5 text-[11px] text-slate-400">“{style.font}” is a Microsoft Office font: visitors without it see a closely matching web font.</p>
            )}
          </div>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 px-6 py-4">
          <div className="flex items-center gap-2">
            <button type="button" onClick={() => set({ hidden: !style.hidden })}
              className={`inline-flex items-center gap-1.5 rounded-xl border px-3 py-2 text-xs font-bold ${style.hidden ? "border-amber-300 bg-amber-50 text-amber-800" : "border-slate-200 text-slate-600 hover:bg-slate-50"}`}>
              {style.hidden ? <><Eye size={14} /> Hidden — show it</> : <><EyeOff size={14} /> Hide on website</>}
            </button>
            <button type="button" onClick={() => { if (window.confirm("Delete this text from the page?")) apply({ text: "", style: { hidden: true } }); }}
              className="inline-flex items-center gap-1.5 rounded-xl border border-red-200 px-3 py-2 text-xs font-bold text-red-600 hover:bg-red-50">
              <Trash2 size={14} /> Delete text
            </button>
          </div>
          <div className="flex items-center gap-2">
            <button type="button" onClick={onClose} className="rounded-xl border border-slate-200 px-4 py-2.5 text-xs font-bold text-slate-600 hover:bg-slate-50">Cancel</button>
            <button type="button" onClick={() => apply()}
              className="inline-flex items-center gap-1.5 rounded-xl bg-blue-600 px-5 py-2.5 text-xs font-black text-white shadow-md hover:bg-blue-700">
              <Check size={14} /> Update Text
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
