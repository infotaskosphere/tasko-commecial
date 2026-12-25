// DesignPicker.jsx — chooses how ONE quotation looks (step 4 of the quotation form).
//
// By default a quotation uses the company's current Sales design, so it shows the company logo and colour exactly as
// its invoices do. This picker lets the user choose any invoice template and any colour theme for this quotation.
import React, { useState } from 'react';
import { Check, ChevronDown, Palette } from 'lucide-react';
import { cn } from '@/lib/utils';
import { COLOR_THEMES, INVOICE_TEMPLATES } from '@/pages/InvoiceTemplates';
import { templateName, themeColor, themeName } from '@/lib/documentDesign';

// `templates` limits the choice to the designs a document can use (default: all invoice templates);
// `lockedLabel` / `sameLabel` rename the two badges for other documents; `defaultOpen` starts with the choices showing.
export default function DesignPicker({
  design, locked, companyName, hasLogo, onPick, onUseSales, salesLabel,
  templates = INVOICE_TEMPLATES, lockedLabel = 'Chosen for this quotation', defaultOpen = false, note = '',
}) {
  const [open, setOpen] = useState(defaultOpen);
  const color = themeColor(design.theme, design.customColor);

  return (
    <div className="flex-none rounded-xl border border-emerald-200 bg-emerald-50/60">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 px-3 py-2 text-xs">
        <span className="h-5 w-5 flex-none rounded-md border border-black/10" style={{ background: color }} />
        <span className="font-bold text-slate-800" data-testid="qtn-design-name">
          {templateName(design.template)} · {themeName(design.theme)}
        </span>
        <span className={cn('rounded-full px-2 py-0.5 text-[10px] font-bold', locked ? 'bg-amber-100 text-amber-800' : 'bg-emerald-100 text-emerald-800')}>
          {locked ? lockedLabel : 'Same as Sales'}
        </span>
        <span className="text-slate-500">
          {hasLogo ? `Logo: ${companyName || 'company'}` : 'No logo uploaded for this company yet (initials are shown)'}
        </span>
        <div className="ml-auto flex items-center gap-2">
          {locked && (
            <button type="button" onClick={onUseSales} className="font-semibold text-blue-600 hover:underline">
              Use Sales design{salesLabel ? ` (${salesLabel})` : ''}
            </button>
          )}
          <button
            type="button"
            onClick={() => setOpen((v) => !v)}
            aria-expanded={open}
            className="inline-flex items-center gap-1 rounded-lg border border-slate-300 bg-white px-2.5 py-1 font-semibold text-slate-700 hover:bg-slate-50"
          >
            <Palette className="h-3.5 w-3.5" />Change design
            <ChevronDown className={cn('h-3.5 w-3.5 transition-transform', open && 'rotate-180')} />
          </button>
        </div>
      </div>

      {note && <p className="border-t border-emerald-200 px-3 py-1.5 text-[11px] text-amber-800" data-testid="design-note">{note}</p>}

      {open && (
        <div className="max-h-[190px] space-y-3 overflow-y-auto border-t border-emerald-200 bg-white px-3 py-3 rounded-b-xl" data-testid="qtn-design-panel">
          <div>
            <p className="mb-1.5 text-[10px] font-bold uppercase tracking-wide text-slate-500">Template ({templates.length})</p>
            <div className="flex flex-wrap gap-1.5">
              {templates.map((t) => (
                <button
                  key={t.id}
                  type="button"
                  title={t.desc}
                  data-testid={`qtn-template-${t.id}`}
                  onClick={() => onPick({ template: t.id })}
                  className={cn(
                    'inline-flex items-center gap-1 rounded-lg border px-2.5 py-1 text-xs font-semibold transition-colors',
                    design.template === t.id ? 'border-blue-500 bg-blue-50 text-blue-700' : 'border-slate-200 bg-white text-slate-600 hover:border-blue-300',
                  )}
                >
                  {design.template === t.id && <Check className="h-3 w-3" />}{t.name}
                </button>
              ))}
            </div>
          </div>
          <div>
            <p className="mb-1.5 text-[10px] font-bold uppercase tracking-wide text-slate-500">Colour theme</p>
            <div className="flex flex-wrap items-center gap-1.5">
              {COLOR_THEMES.map((t) => (
                <button
                  key={t.id}
                  type="button"
                  title={t.name}
                  data-testid={`qtn-theme-${t.id}`}
                  onClick={() => onPick({ theme: t.id })}
                  className={cn(
                    'inline-flex items-center gap-1.5 rounded-lg border px-2 py-1 text-xs font-semibold transition-colors',
                    design.theme === t.id ? 'border-blue-500 bg-blue-50 text-blue-700' : 'border-slate-200 bg-white text-slate-600 hover:border-blue-300',
                  )}
                >
                  <span className="relative h-4 w-4 overflow-hidden rounded" style={{ background: t.primary }}>
                    <span className="absolute bottom-0 right-0 h-2 w-2" style={{ background: t.secondary }} />
                  </span>
                  {t.name}
                </button>
              ))}
              <label className={cn(
                'inline-flex cursor-pointer items-center gap-1.5 rounded-lg border px-2 py-1 text-xs font-semibold',
                design.theme === 'custom' ? 'border-blue-500 bg-blue-50 text-blue-700' : 'border-slate-200 bg-white text-slate-600',
              )}>
                <input
                  type="color"
                  value={/^#[0-9a-f]{6}$/i.test(design.customColor || '') ? design.customColor : '#0D3B66'}
                  onChange={(e) => onPick({ theme: 'custom', customColor: e.target.value })}
                  aria-label="Custom colour"
                  className="h-4 w-4 cursor-pointer rounded border-0 bg-transparent p-0"
                />
                Custom colour
              </label>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
