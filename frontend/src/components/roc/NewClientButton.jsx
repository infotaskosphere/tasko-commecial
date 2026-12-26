// "New client" beside the company list: adds the client to the directory (same rules as the Clients page), then
// picks it in ROC Sphere. A name or CIN already in the directory is not added a second time.
import React, { useState } from 'react';
import { createPortal } from 'react-dom';
import { Loader2, Plus, X } from 'lucide-react';
import { toast } from 'sonner';
import api from '@/lib/api';
import { NAVY, styles } from './pvt/ui';
import { belongs } from './AnnualDocsTab';

const TYPES = [['pvt_ltd', 'Private Limited'], ['public_ltd', 'Public Limited'], ['section_8', 'Section 8']];
const blank = (llp, s8) => ({ company_name: '', client_type: llp ? 'llp' : s8 ? 'section_8' : 'pvt_ltd', number: '', email: '', phone: '' });
const detail = (e) => {
  const d = e?.response?.data?.detail;
  if (typeof d === 'string') return d;
  if (Array.isArray(d) && d[0]) return `${d[0].loc?.slice(-1)[0] || 'A field'}: ${d[0].msg}`;
  return 'The client could not be saved. Please try again.';
};

export default function NewClientButton({ section, llp, compact, onReload, onAdded, isDark }) {
  const s = styles(isDark);
  const [open, setOpen] = useState(false);
  const s8 = section === 's8';
  const [form, setForm] = useState(() => blank(llp, s8));
  const [retype, setRetype] = useState(null);           // already a client, but of a type ROC Sphere leaves out
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const set = (k) => (e) => setForm({ ...form, [k]: e.target.value });
  const close = () => { setOpen(false); setForm(blank(llp, s8)); setError(''); setRetype(null); };

  // the company master for this client, once ROC Sphere has picked it up
  const show = async (clientId) => {
    const list = await onReload();
    const company = (list || []).find((c) => c.client_id === clientId);
    if (company && section && !belongs(section, company)) {
      toast.info(`${company.company_name} is listed on the ${section === 's8' ? 'Pvt | Public Ltd' : 'Section 8'} tab.`);
    } else if (company) onAdded(company);
    return company;
  };

  const save = async (e) => {
    e.preventDefault();
    const name = form.company_name.trim();
    const number = form.number.trim().toUpperCase();
    if (name.length < 3) { setError('Type the full name.'); return; }
    setBusy(true); setError('');
    try {
      const { data: found } = await api.get('/roc-sphere/clients-match', { params: { company_name: name, number }, _silent: true, cache: false });
      if (found.match) {
        const company = await show(found.match.client_id);
        if (company) { toast.info(`${found.match.company_name} is already a client, so it is selected.`); close(); }
        else {
          setError(`Already in your client directory as “${found.match.company_name}”.`);
          if (!llp) setRetype(found.match);
        }
      } else {
        const { data } = await api.post('/clients', {
          company_name: name, client_type: form.client_type, email: form.email.trim() || null, phone: form.phone.trim() || null,
          [llp ? 'llpin' : 'cin']: number || null,
        }, { _silent: true });
        const company = await show(data.id);
        toast.success(company ? `${name} added to your clients and selected.` : `${name} added to your clients. It will show here once approved.`);
        close();
      }
    } catch (err) { setError(detail(err)); }
    setBusy(false);
  };

  const mark = async () => {
    setBusy(true); setError('');
    try {
      await api.post('/roc-sphere/clients-mark', { client_id: retype.client_id, client_type: form.client_type }, { _silent: true });
      if (await show(retype.client_id)) { toast.success('Client type changed, and it is selected.'); close(); }
      else setError('The type was changed. It is listed on the other Annual Compliance tab.');
    } catch (err) { setError(detail(err)); }
    setRetype(null); setBusy(false);
  };

  const field = (label, k, extra = {}) => (
    <label className="block">
      <span className={`block text-[11.5px] font-semibold mb-0.5 ${s.muted}`}>{label}</span>
      <input className={s.input} value={form[k]} onChange={set(k)} {...extra} />
    </label>
  );

  return (
    <>
      {compact ? (
        <button type="button" title="New client" aria-label="New client" onClick={() => setOpen(true)} className="p-1.5 rounded-lg bg-blue-600 hover:bg-blue-700 text-white"><Plus size={14} /></button>
      ) : <button type="button" className={`${s.btn} !h-9`} onClick={() => setOpen(true)}><Plus className="w-3.5 h-3.5" />New client</button>}
      {open && createPortal(
        <div className="fixed inset-0 z-[1200] bg-slate-900/60 flex items-center justify-center p-3" role="dialog" aria-modal="true" aria-label="Add a new client">
          <form onSubmit={save} className={`w-full max-w-[440px] max-h-[92vh] flex flex-col border shadow-xl ${s.card}`}>
            <div className="flex items-center justify-between px-3 h-10 text-white" style={{ background: NAVY }}>
              <span className="text-[13px] font-semibold">Add a new client</span>
              <button type="button" onClick={close} aria-label="Close"><X className="w-4 h-4" /></button>
            </div>
            <div className="p-3 space-y-2 overflow-y-auto">
              {field(llp ? 'LLP name' : 'Company name', 'company_name', { autoFocus: true, placeholder: llp ? '… LLP' : '… Private Limited' })}
              <div className="grid grid-cols-2 gap-2">
                {!llp && (
                  <label className="block">
                    <span className={`block text-[11.5px] font-semibold mb-0.5 ${s.muted}`}>Type</span>
                    <select className={s.input} value={form.client_type} onChange={set('client_type')}>{TYPES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select>
                  </label>
                )}
                {field(llp ? 'LLPIN (optional)' : 'CIN (optional)', 'number')}
                {field('Email (optional)', 'email', { type: 'email' })}
                {field('Phone (optional)', 'phone', { inputMode: 'tel' })}
              </div>
              <p className={`text-[11.5px] ${s.muted}`}>The other details are filled from the documents you upload next.</p>
              {error && <p role="alert" className="text-[12px] border border-red-300 bg-red-50 text-red-800 px-2.5 py-1.5">{error}</p>}
              {retype && (
                <button type="button" className={`${s.btn} w-full`} onClick={mark} disabled={busy}>
                  Set its type to {TYPES.find(([v]) => v === form.client_type)?.[1]} and select it
                </button>
              )}
            </div>
            <div className={`flex justify-end gap-2 p-2.5 border-t ${s.line}`}>
              <button type="button" className={s.btn} onClick={close}>Cancel</button>
              <button type="submit" className={s.primary} style={{ background: NAVY }} disabled={busy}>{busy && <Loader2 className="w-3.5 h-3.5 animate-spin" />}Add client</button>
            </div>
          </form>
        </div>,
        document.body,
      )}
    </>
  );
}
