// "Your branding on the report": what stands at the top of every page and the services line at its foot.
import React, { useEffect, useRef, useState } from 'react';
import { ImageIcon, Save, Star, X } from 'lucide-react';
import { toast } from 'sonner';
import api from '@/lib/api';
import { NAVY, styles } from '@/components/roc/pvt/ui';
import { getBranding, reason, saveBranding, themeOf } from './api';

const WATERMARKS = ['', 'CONFIDENTIAL', 'DRAFT', 'FOR REVIEW', 'PRIVILEGED', 'CUSTOM'];
const logoOf = (co) => co?.tm_logo_base64 || co?.logo_base64 || null;
const addressOf = (co) => [co?.address, co?.city, co?.phone && `Phone ${co.phone}`, co?.email].filter(Boolean).join(', ');

export const watermarkOf = (b) => (b.watermark === 'CUSTOM' ? b.customWatermark || '' : b.watermark || '');

/** A picture made small enough to keep: at most 1600 wide and about 300 KB. */
function shrink(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onerror = reject;
    reader.onload = () => {
      const img = new Image();
      img.onerror = reject;
      img.onload = () => {
        let width = Math.min(1600, img.width);
        for (let quality = 0.9; width > 300; quality -= 0.1, width = quality < 0.6 ? Math.round(width * 0.8) : width) {
          const canvas = document.createElement('canvas');
          canvas.width = width;
          canvas.height = Math.max(1, Math.round((img.height * width) / img.width));
          const ctx = canvas.getContext('2d');
          ctx.fillStyle = '#fff';
          ctx.fillRect(0, 0, canvas.width, canvas.height);
          ctx.drawImage(img, 0, 0, canvas.width, canvas.height);
          const out = canvas.toDataURL('image/jpeg', Math.max(0.6, quality));
          if (out.length <= 420000) return resolve(out);
        }
        return reject(new Error('too large'));
      };
      img.src = reader.result;
    };
    reader.readAsDataURL(file);
  });
}

export default function BrandingCard({ isDark, companies, branding, onBrandingChange, brand, setBrand, setTheme, theme }) {
  const s = styles(isDark);
  const logoInput = useRef(null);
  const letterInput = useRef(null);
  const [saving, setSaving] = useState(false);
  const firm = companies.find((c) => String(c.id) === brand.company_id);
  const set = (patch) => setBrand((b) => ({ ...b, ...patch }));
  const label = `block text-[11px] font-semibold uppercase tracking-wide mb-1 ${s.muted}`;

  const pick = async (id, keepLogo) => {
    const co = companies.find((c) => String(c.id) === id);
    set({ company_id: id });
    // as before: the firm's logo, and its name in the footer of the one-page PDF reports
    if (co && !keepLogo) {
      onBrandingChange({ ...branding, logo: logoOf(co), logoName: logoOf(co) ? co.name : null,
        footer: `Prepared by ${co.name}${co.gstin ? ` · GSTIN: ${co.gstin}` : ''}`, tagline: branding.tagline || 'Trademark Availability Report' });
    }
    let saved = {};
    try { saved = await getBranding(id); } catch { /* nothing kept for this firm yet */ }
    set({ header: saved.header || 'logo', letterhead: saved.letterhead || '', services: saved.services || '', address: saved.address || addressOf(co) });
    if (saved.theme && setTheme) setTheme(saved.theme);
  };

  // the saved default firm (else the first one) once the companies arrive
  useEffect(() => {
    if (brand.company_id || !companies.length) return;
    const mine = companies.find((c) => String(c.id) === String(branding.defaultCompanyId)) || companies[0];
    pick(String(mine.id), !!branding.logo);
  }, [companies]); // eslint-disable-line react-hooks/exhaustive-deps

  const readLogo = (e) => {
    const f = e.target.files?.[0];
    e.target.value = '';
    if (!f) return;
    if (!/^image\/(png|jpe?g|webp)$/.test(f.type)) return toast.error('Use a PNG or JPG picture for the logo.');
    if (f.size > 500000) return toast.error('The logo must be under 500 KB.');
    const reader = new FileReader();
    reader.onload = () => onBrandingChange({ ...branding, logo: reader.result, logoName: f.name });
    reader.readAsDataURL(f);
  };

  const readLetterhead = async (e) => {
    const f = e.target.files?.[0];
    e.target.value = '';
    if (!f) return;
    if (!/^image\//.test(f.type)) return toast.error('Choose a picture of your letterhead (PNG or JPG).');
    try { set({ letterhead: await shrink(f) }); } catch { toast.error('That picture could not be used. Try another.'); }
  };

  const keep = async () => {
    setSaving(true);
    try {
      await saveBranding({ company_id: brand.company_id, header: brand.header, letterhead: brand.letterhead, address: brand.address, services: brand.services, theme });
      toast.success(`Saved for ${firm?.name || 'the firm'}. Everyone in the firm gets this look.`);
    } catch (e) {
      toast.error(await reason(e, 'Could not save. Ask an admin for edit access to Trademark Sphere.'));
    } finally { setSaving(false); }
  };

  const setDefault = () => {
    onBrandingChange({ ...branding, defaultCompanyId: brand.company_id, defaultCompanyName: firm?.name || '' });
    api.post('/trademark-qc/branding-preference', { default_company_id: brand.company_id, default_company_name: firm?.name || '',
      footer: branding.footer || '', tagline: branding.tagline || '', watermark: branding.watermark || '' }).catch(() => {});
    toast.success(`${firm?.name || 'This firm'} will be chosen next time.`);
  };

  const clearDefault = () => {
    onBrandingChange({ ...branding, defaultCompanyId: null, defaultCompanyName: null });
    toast('Default firm cleared');
  };

  const th = themeOf(theme);
  const isDefault = !!brand.company_id && String(branding.defaultCompanyId || '') === brand.company_id;
  const seg = (on) => `flex-1 h-8 px-2 text-[12px] font-semibold border ${on ? 'text-white border-transparent' : `${s.line} ${s.muted}`}`;
  const remove = (onClick, name) => (
    <button type="button" aria-label={name} title={name} onClick={onClick} className={`${s.btn} !px-2`}><X className="w-3.5 h-3.5" /></button>
  );

  return (
    <section className={`border rounded-xl p-4 space-y-3 min-w-0 ${s.card}`}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className={`text-sm font-semibold ${s.text}`}>Your branding on the report</h3>
        <button type="button" className={s.btn} disabled={saving} onClick={keep}><Save className="w-3.5 h-3.5" />{saving ? 'Saving…' : 'Save for the firm'}</button>
      </div>

      <div>
        <span className={label}>Firm</span>
        <div className="flex gap-2">
          <select aria-label="Firm" className={s.input} value={brand.company_id} onChange={(e) => pick(e.target.value)}>
            {!brand.company_id && <option value="">Select company</option>}
            {companies.map((c) => <option key={c.id} value={String(c.id)}>{c.name}</option>)}
          </select>
          {brand.company_id && !isDefault && <button type="button" className={s.btn} onClick={setDefault}><Star className="w-3.5 h-3.5" />Set as default</button>}
          {isDefault && <button type="button" className={s.btn} title="Stop choosing this firm by itself" onClick={clearDefault}><Star className="w-3.5 h-3.5 fill-current text-amber-500" />Default<X className="w-3 h-3" /></button>}
        </div>
      </div>

      <div>
        <span className={label}>Top of each page</span>
        <div className="flex" role="group" aria-label="Top of each page">
          {[['logo', 'My logo'], ['letterhead', 'My letterhead'], ['none', 'Nothing']].map(([id, text]) => (
            <button key={id} type="button" aria-pressed={brand.header === id} onClick={() => set({ header: id })} className={seg(brand.header === id)}
              style={brand.header === id ? { background: NAVY } : undefined}>{text}</button>
          ))}
        </div>
      </div>

      {brand.header === 'logo' && (
        <div className="grid gap-2 sm:grid-cols-[180px_minmax(0,1fr)]">
          <div>
            <span className={label}>Logo</span>
            <input ref={logoInput} type="file" accept="image/png,image/jpeg,image/webp" hidden onChange={readLogo} />
            <div className="flex gap-1">
              <button type="button" className={`${s.btn} flex-1`} onClick={() => logoInput.current?.click()}><ImageIcon className="w-3.5 h-3.5" />{branding.logo ? 'Change' : 'Upload logo'}</button>
              {branding.logo && remove(() => onBrandingChange({ ...branding, logo: null, logoName: null }), 'Remove the logo')}
            </div>
          </div>
          <div>
            <span className={label}>Address under your firm name</span>
            <input aria-label="Firm address" className={s.input} maxLength={220} value={brand.address} onChange={(e) => set({ address: e.target.value })} />
          </div>
        </div>
      )}
      {brand.header === 'letterhead' && (
        <div>
          <span className={label}>Letterhead picture (wide, such as 2100 × 300)</span>
          <input ref={letterInput} type="file" accept="image/*" hidden onChange={readLetterhead} />
          <div className="flex gap-1">
            <button type="button" className={s.btn} onClick={() => letterInput.current?.click()}><ImageIcon className="w-3.5 h-3.5" />{brand.letterhead ? 'Change picture' : 'Upload letterhead'}</button>
            {brand.letterhead && remove(() => set({ letterhead: '' }), 'Remove the letterhead')}
          </div>
        </div>
      )}

      <div>
        <span className={label}>Your services (foot of every page)</span>
        <textarea aria-label="Your services" className={`${s.input} py-1 resize-none`} style={{ height: 52, minHeight: 52 }} maxLength={420} value={brand.services}
          onChange={(e) => set({ services: e.target.value })} placeholder="Company Secretarial | ROC Compliance | Trademark | GST | Income Tax" />
      </div>

      <div className="grid gap-2 sm:grid-cols-2">
        <div>
          <span className={label}>Watermark</span>
          <select aria-label="Watermark" className={s.input} value={branding.watermark || ''} onChange={(e) => onBrandingChange({ ...branding, watermark: e.target.value })}>
            {WATERMARKS.map((w) => <option key={w} value={w}>{w || 'No watermark'}</option>)}
          </select>
        </div>
        {branding.watermark === 'CUSTOM' && (
          <div>
            <span className={label}>Watermark words</span>
            <input aria-label="Watermark words" className={s.input} maxLength={24} value={branding.customWatermark || ''} onChange={(e) => onBrandingChange({ ...branding, customWatermark: e.target.value })} />
          </div>
        )}
      </div>

      <div className="border border-slate-300 bg-white text-black p-2" aria-label="How a page will look">
        <PageHead brand={brand} branding={branding} firm={firm?.name} theme={th} small />
        <div className="h-5" />
        <PageFoot brand={brand} client="" theme={th} small />
      </div>

      <details>
        <summary className={`cursor-pointer text-[11.5px] font-semibold ${s.muted}`}>Footer and tagline of the one-page PDF reports</summary>
        <div className="grid gap-2 sm:grid-cols-2 mt-2">
          <div><span className={label}>Footer text</span><input aria-label="Footer text" className={s.input} value={branding.footer || ''} onChange={(e) => onBrandingChange({ ...branding, footer: e.target.value })} /></div>
          <div><span className={label}>Header tagline</span><input aria-label="Header tagline" className={s.input} value={branding.tagline || ''} onChange={(e) => onBrandingChange({ ...branding, tagline: e.target.value })} /></div>
        </div>
      </details>
    </section>
  );
}

/** The top of a report page as the download draws it (screen preview; the file is made by the server). */
function PageHead({ brand, branding, firm, theme, small }) {
  if (brand.header === 'letterhead' && brand.letterhead) {
    return <img src={brand.letterhead} alt="Letterhead" style={{ display: 'block', width: '100%', maxHeight: small ? 48 : 190, objectFit: 'contain' }} />;
  }
  if (brand.header === 'none' || (!branding.logo && !firm)) return null;
  return (
    <div style={{ display: 'flex', alignItems: 'flex-start', justifyContent: 'space-between', gap: 12, borderBottom: `2px solid ${theme.accent}`, paddingBottom: small ? 4 : 10 }}>
      {branding.logo ? <img src={branding.logo} alt="Logo" style={{ height: small ? 26 : 64, maxWidth: small ? 110 : 245, objectFit: 'contain' }} /> : <span />}
      <div style={{ textAlign: 'right', minWidth: 0 }}>
        <div style={{ fontWeight: 700, color: theme.main, fontSize: small ? 11 : 17 }}>{firm}</div>
        <div style={{ color: '#4B5563', fontSize: small ? 8.5 : 11 }}>{brand.address}</div>
      </div>
    </div>
  );
}

function PageFoot({ brand, client, theme, small }) {
  return (
    <div style={{ borderTop: `1px solid ${theme.accent}`, paddingTop: small ? 3 : 6, fontSize: small ? 8 : 10, color: '#374151' }}>
      {brand.services && <div><b style={{ color: theme.main }}>OUR SERVICES&nbsp;&nbsp;</b>{brand.services}</div>}
      <div style={{ display: 'flex', justifyContent: 'space-between', color: '#6B7280' }}>
        <span>{client ? `Confidential. Prepared for ${client}.` : 'Confidential.'}</span><span>Page numbers are added in the file</span>
      </div>
    </div>
  );
}
