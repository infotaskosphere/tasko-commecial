// Editors used inside the section drawer: the hero's app slider and any list of cards
// (modules, pricing plans, testimonials, FAQs ...).
import React, { useState } from "react";
import {
  ArrowDown, ArrowUp, ChevronDown, ChevronRight, Copy, Eye, EyeOff,
  Image as ImageIcon, Plus, RotateCcw, Trash2,
} from "lucide-react";
import { HERO_MODULES, SHOW_SLIDE_EVENT } from "./WebsiteRenderer";
import { LAUNCH_OFFER, launchOfferIsOn } from "./pricingPlans";

const input = "mt-1 w-full rounded-xl border border-slate-200 px-3 py-2 text-xs outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-100";
const label = "block text-[11px] font-bold text-slate-600";

function move(list, from, to) {
  if (to < 0 || to >= list.length) return list;
  const next = [...list];
  const [item] = next.splice(from, 1);
  next.splice(to, 0, item);
  return next;
}

function IconButton({ title, onClick, disabled, children, danger }) {
  return (
    <button type="button" title={title} aria-label={title} onClick={onClick} disabled={disabled}
      className={`rounded-lg p-1.5 transition disabled:opacity-30 ${danger ? "text-slate-400 hover:bg-red-50 hover:text-red-600" : "text-slate-400 hover:bg-slate-100 hover:text-slate-700"}`}>
      {children}
    </button>
  );
}

/** Pricing → Launch offer strip: on or off. It also goes away by itself after its last day. */
export function LaunchOfferSwitch({ section, onPatchData }) {
  const chosen = (section.data || {}).launchOffer !== false;
  const ended = chosen && !launchOfferIsOn(section.data);
  return (
    <div className="flex items-center justify-between gap-3 rounded-2xl border border-blue-100 bg-blue-50/40 p-3.5">
      <div>
        <p className="text-xs font-black text-slate-800">Launch offer strip</p>
        <p className="text-[11px] text-slate-500">{ended ? "The offer has ended, so visitors no longer see it." : `${LAUNCH_OFFER.price} ${LAUNCH_OFFER.period}. ${LAUNCH_OFFER.limit}. Ends by itself.`}</p>
      </div>
      <button type="button" role="switch" aria-checked={chosen} aria-label="Launch offer strip" onClick={() => onPatchData(section.id, { launchOffer: !chosen })}
        className={`relative h-6 w-11 shrink-0 rounded-full transition ${chosen ? "bg-blue-600" : "bg-slate-300"}`}>
        <span className={`absolute top-0.5 h-5 w-5 rounded-full bg-white shadow transition ${chosen ? "left-[22px]" : "left-0.5"}`} />
      </button>
    </div>
  );
}

/** Hero → App slider: turn on/off, speed, and every slide (logo, name, text, button, link). */
export function HeroSlidesEditor({ section, slides, onPatchData, onPatchSlides, onPickLogo }) {
  const d = section.data || {};
  const on = d.moduleSlider !== false;
  const [open, setOpen] = useState(null);
  const set = (key, patch) => onPatchSlides(section.id, slides.map((m) => (m.key === key ? { ...m, ...patch } : m)));
  const show = (key) => window.dispatchEvent(new CustomEvent(SHOW_SLIDE_EVENT, { detail: { sectionId: section.id, key } }));
  const visibleCount = slides.filter((m) => m.visible !== false).length;

  return (
    <div className="space-y-3 rounded-2xl border border-blue-100 bg-blue-50/40 p-3.5">
      <div className="flex items-center justify-between">
        <div>
          <p className="text-xs font-black text-slate-800">App slider</p>
          <p className="text-[11px] text-slate-500">Shows each app in turn; the description and main button follow the slide.</p>
        </div>
        <button type="button" role="switch" aria-checked={on} onClick={() => onPatchData(section.id, { moduleSlider: !on })}
          className={`relative h-6 w-11 shrink-0 rounded-full transition ${on ? "bg-blue-600" : "bg-slate-300"}`}>
          <span className={`absolute top-0.5 h-5 w-5 rounded-full bg-white shadow transition ${on ? "left-[22px]" : "left-0.5"}`} />
        </button>
      </div>

      {on && (
        <>
          <div>
            <div className="flex items-center justify-between">
              <span className={label}>Time on each slide</span>
              <span className="text-[11px] font-bold text-slate-700">{Number(d.slideInterval) || 4.5}s</span>
            </div>
            <input type="range" min={2} max={12} step={0.5} value={Number(d.slideInterval) || 4.5}
              onChange={(e) => onPatchData(section.id, { slideInterval: Number(e.target.value) })} className="mt-1 w-full accent-blue-600" />
          </div>

          <div className="space-y-2">
            {slides.map((m, i) => {
              const expanded = open === m.key;
              const hidden = m.visible === false;
              return (
                <div key={m.key} className={`group/slide rounded-xl border bg-white ${expanded ? "border-blue-300 shadow-sm" : "border-slate-200"} ${hidden ? "opacity-60" : ""}`}>
                  <div className="flex items-center gap-2 px-2 py-1.5">
                    <span className="w-4 shrink-0 text-center text-[10px] font-bold text-slate-400">{i + 1}</span>
                    <button type="button" data-slide-row={m.key} onClick={() => { setOpen(expanded ? null : m.key); show(m.key); }} className="flex min-w-0 flex-1 items-center gap-2 text-left">
                      <span className="flex h-8 w-12 shrink-0 items-center justify-center overflow-hidden rounded-md border border-slate-100 bg-white">
                        {m.logo ? <img src={m.logo} alt="" className="max-h-7 max-w-[44px] object-contain" /> : <ImageIcon size={14} className="text-slate-300" />}
                      </span>
                      <span className="min-w-0">
                        <span className="block truncate text-xs font-bold text-slate-800">{m.name || "Untitled app"}</span>
                        <span className="block truncate text-[10px] text-slate-400">{m.route || "no link"}</span>
                      </span>
                      {expanded ? <ChevronDown size={14} className="ml-auto text-slate-400" /> : <ChevronRight size={14} className="ml-auto text-slate-400" />}
                    </button>
                    <span className="hidden items-center group-hover/slide:flex group-focus-within/slide:flex">
                      <IconButton title="Move up" onClick={() => onPatchSlides(section.id, move(slides, i, i - 1))} disabled={i === 0}><ArrowUp size={13} /></IconButton>
                      <IconButton title="Move down" onClick={() => onPatchSlides(section.id, move(slides, i, i + 1))} disabled={i === slides.length - 1}><ArrowDown size={13} /></IconButton>
                    </span>
                    <IconButton title={hidden ? "Show this slide" : "Hide this slide"} onClick={() => set(m.key, { visible: hidden })}
                      disabled={!hidden && visibleCount <= 1}>{hidden ? <EyeOff size={13} /> : <Eye size={13} />}</IconButton>
                  </div>
                  {expanded && (
                    <div className="space-y-2.5 border-t border-slate-100 px-3 py-3">
                      <div className="flex items-center gap-3">
                        <div className="flex h-14 w-24 items-center justify-center rounded-xl border border-slate-100 bg-slate-50">
                          {m.logo ? <img src={m.logo} alt="" className="max-h-12 max-w-[88px] object-contain" /> : <ImageIcon size={18} className="text-slate-300" />}
                        </div>
                        <button type="button" onClick={() => onPickLogo(section.id, m.key, m.logo)}
                          className="rounded-xl bg-blue-600 px-3 py-1.5 text-xs font-bold text-white hover:bg-blue-700">
                          {m.logo ? "Change logo" : "Choose logo"}
                        </button>
                      </div>
                      <div>
                        <label className={label}>App name</label>
                        <input className={input} value={m.name || ""} onChange={(e) => set(m.key, { name: e.target.value })} />
                      </div>
                      <div>
                        <label className={label}>Description <span className="font-normal text-slate-400">({(m.description || "").length}/160)</span></label>
                        <textarea rows={3} maxLength={160} className={`${input} leading-relaxed`} value={m.description || ""}
                          onChange={(e) => set(m.key, { description: e.target.value })} />
                      </div>
                      <div className="grid grid-cols-2 gap-2">
                        <div>
                          <label className={label}>Button text</label>
                          <input className={input} placeholder={`Explore ${m.name || ""}`} value={m.buttonText || ""}
                            onChange={(e) => set(m.key, { buttonText: e.target.value })} />
                        </div>
                        <div>
                          <label className={label}>Button link</label>
                          <input className={input} placeholder="/dashboard" value={m.route || ""} onChange={(e) => set(m.key, { route: e.target.value })} />
                        </div>
                      </div>
                      <div className="flex justify-between pt-1">
                        <button type="button" onClick={() => {
                          const copy = { ...m, key: `${m.key}-${Date.now().toString(36)}`, name: `${m.name} (copy)` };
                          const next = [...slides]; next.splice(i + 1, 0, copy); onPatchSlides(section.id, next); setOpen(copy.key);
                        }} className="inline-flex items-center gap-1 text-[11px] font-semibold text-slate-500 hover:text-slate-800">
                          <Copy size={12} /> Duplicate
                        </button>
                        <button type="button" disabled={slides.length <= 1} onClick={() => {
                          if (window.confirm(`Remove the "${m.name}" slide?`)) onPatchSlides(section.id, slides.filter((x) => x.key !== m.key));
                        }} className="inline-flex items-center gap-1 text-[11px] font-semibold text-red-500 hover:text-red-700 disabled:opacity-40">
                          <Trash2 size={12} /> Remove
                        </button>
                      </div>
                    </div>
                  )}
                </div>
              );
            })}
          </div>

          <div className="flex flex-wrap gap-2">
            <button type="button" onClick={() => {
              const item = { key: `app-${Date.now().toString(36)}`, name: "New app", logo: "", route: "/login", description: "" };
              onPatchSlides(section.id, [...slides, item]); setOpen(item.key);
            }} className="inline-flex items-center gap-1 rounded-xl border border-slate-200 bg-white px-3 py-1.5 text-xs font-bold text-blue-600 hover:bg-slate-50">
              <Plus size={13} /> Add slide
            </button>
            <button type="button" onClick={() => {
              if (window.confirm("Put back the standard app slides? Your slide changes will be replaced.")) onPatchSlides(section.id, JSON.parse(JSON.stringify(HERO_MODULES)));
            }} className="inline-flex items-center gap-1 rounded-xl px-3 py-1.5 text-xs font-semibold text-slate-500 hover:bg-slate-100">
              <RotateCcw size={12} /> Standard apps
            </button>
          </div>
        </>
      )}
    </div>
  );
}

const FIELD_LABELS = {
  title: "Title", name: "Name", description: "Description", route: "Link", href: "Link", price: "Price",
  period: "Period", question: "Question", answer: "Answer", quote: "Quote", author: "Author", role: "Role",
  label: "Label", value: "Value", text: "Text", featured: "Highlight this one",
};
const LONG = new Set(["description", "answer", "quote", "text", "body"]);

/** Any list of cards in a section (data.items): edit, add, duplicate, reorder, remove. */
export function ItemsEditor({ section, onPatchData, heading = "Items" }) {
  const items = section.data?.items;
  const [open, setOpen] = useState(null);
  if (!Array.isArray(items) || !items.length || typeof items[0] !== "object") return null;
  const keys = Array.from(new Set(items.flatMap((it) => Object.keys(it || {}))))
    .filter((k) => ["string", "number", "boolean"].includes(typeof items.find((it) => it?.[k] !== undefined)?.[k]));
  const setItems = (next) => onPatchData(section.id, { items: next });
  const titleOf = (it, i) => it.title || it.name || it.question || it.label || it.author || `Item ${i + 1}`;
  const blank = () => Object.fromEntries(keys.map((k) => [k, typeof items[0][k] === "boolean" ? false : ""]));

  return (
    <div className="space-y-2">
      <span className="text-[11px] font-bold uppercase tracking-wider text-slate-400">{heading}</span>
      {items.map((it, i) => {
        const expanded = open === i;
        return (
          <div key={i} className={`rounded-xl border bg-white ${expanded ? "border-blue-300 shadow-sm" : "border-slate-200"}`}>
            <div className="flex items-center gap-1 px-2 py-1.5">
              <button type="button" onClick={() => setOpen(expanded ? null : i)} className="flex min-w-0 flex-1 items-center gap-2 text-left">
                {expanded ? <ChevronDown size={14} className="text-slate-400" /> : <ChevronRight size={14} className="text-slate-400" />}
                <span className="truncate text-xs font-bold text-slate-800">{titleOf(it, i)}</span>
              </button>
              <IconButton title="Move up" onClick={() => { setItems(move(items, i, i - 1)); setOpen(null); }} disabled={i === 0}><ArrowUp size={13} /></IconButton>
              <IconButton title="Move down" onClick={() => { setItems(move(items, i, i + 1)); setOpen(null); }} disabled={i === items.length - 1}><ArrowDown size={13} /></IconButton>
              <IconButton title="Duplicate" onClick={() => { const n = [...items]; n.splice(i + 1, 0, { ...it }); setItems(n); }}><Copy size={13} /></IconButton>
              <IconButton title="Remove" danger onClick={() => { if (window.confirm(`Remove "${titleOf(it, i)}"?`)) { setItems(items.filter((_, j) => j !== i)); setOpen(null); } }}><Trash2 size={13} /></IconButton>
            </div>
            {expanded && (
              <div className="space-y-2.5 border-t border-slate-100 px-3 py-3">
                {keys.map((k) => typeof items[0][k] === "boolean" || typeof it[k] === "boolean" ? (
                  <label key={k} className="flex items-center gap-2 text-xs font-semibold text-slate-700">
                    <input type="checkbox" checked={!!it[k]} onChange={(e) => setItems(items.map((x, j) => (j === i ? { ...x, [k]: e.target.checked } : x)))} />
                    {FIELD_LABELS[k] || k}
                  </label>
                ) : (
                  <div key={k}>
                    <label className={label}>{FIELD_LABELS[k] || k.replace(/_/g, " ")}</label>
                    {LONG.has(k) ? (
                      <textarea rows={3} className={`${input} leading-relaxed`} value={it[k] ?? ""}
                        onChange={(e) => setItems(items.map((x, j) => (j === i ? { ...x, [k]: e.target.value } : x)))} />
                    ) : (
                      <input className={input} value={it[k] ?? ""}
                        onChange={(e) => setItems(items.map((x, j) => (j === i ? { ...x, [k]: e.target.value } : x)))} />
                    )}
                  </div>
                ))}
              </div>
            )}
          </div>
        );
      })}
      <button type="button" onClick={() => { setItems([...items, blank()]); setOpen(items.length); }}
        className="inline-flex items-center gap-1 rounded-xl border border-slate-200 bg-white px-3 py-1.5 text-xs font-bold text-blue-600 hover:bg-slate-50">
        <Plus size={13} /> Add {heading.toLowerCase().replace(/s$/, "")}
      </button>
    </div>
  );
}
