// "+" beside the client list, as in ROC Sphere: a new client goes into the directory and is chosen straight away.
import React, { useState } from 'react';
import { createPortal } from 'react-dom';
import { Loader2, Plus, X } from 'lucide-react';
import { toast } from 'sonner';
import api from '@/lib/api';
import { useAuth } from '@/contexts/AuthContext';
import { NAVY, styles } from '@/components/roc/pvt/ui';

const TYPES = [['proprietor', 'Proprietor'], ['pvt_ltd', 'Private Limited'], ['llp', 'LLP'], ['public_ltd', 'Public Limited'],
  ['section_8', 'Section 8 Company'], ['partnership', 'Partnership'], ['huf', 'HUF'], ['trust', 'Trust'], ['other', 'Other']];
const BLANK = { company_name: '', client_type: 'proprietor', address: '', email: '', phone: '' };
const detail = (e) => {
  const d = e?.response?.data?.detail;
  if (typeof d === 'string') return d;
  if (Array.isArray(d) && d[0]) return `${d[0].loc?.slice(-1)[0] || 'A field'}: ${d[0].msg}`;
  return 'The client could not be saved. Please try again.';
};

export default function AddClient({ clients, onAdded, isDark }) {
  const s = styles(isDark);
  const { user } = useAuth();
  const approves = user?.role === 'admin' || !!user?.permissions?.can_approve_clients;
  const [open, setOpen] = useState(false);
  const [form, setForm] = useState(BLANK);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const set = (k) => (e) => setForm({ ...form, [k]: e.target.value });
  const close = () => { setOpen(false); setForm(BLANK); setError(''); };

  const save = async (e) => {
    e.preventDefault();
    const name = form.company_name.trim();
    if (name.length < 3) { setError('Type the full name.'); return; }
    setBusy(true); setError('');
    try {
      // the directory is also asked, as it may hold the name spelt another way
      const match = await api.get('/roc-sphere/clients-match', { params: { company_name: name, number: '' }, _silent: true, cache: false })
        .then(({ data }) => data.match, () => null);
      const found = clients.find((c) => (match ? String(c.id) === String(match.client_id) : String(c.company_name || '').trim().toLowerCase() === name.toLowerCase()));
      if (found) { onAdded(found); toast.info(`${found.company_name} is already a client, so it is selected.`); close(); setBusy(false); return; }
      if (match) { setError(`Already in your client directory as “${match.company_name}”.`); setBusy(false); return; }
      const { data } = await api.post('/clients', {
        company_name: name, client_type: form.client_type, address: form.address.trim() || null,
        email: form.email.trim() || null, phone: form.phone.trim() || null,
      }, { _silent: true });
      onAdded(data);
      toast.success(approves ? `${name} added to your clients and selected.` : `${name} is filled in. It joins your client list once approved.`);
      close();
    } catch (err) { setError(detail(err)); }
    setBusy(false);
  };

  const field = (text, k, extra = {}) => (
    <label className="block">
      <span className={`block text-[11.5px] font-semibold mb-0.5 ${s.muted}`}>{text}</span>
      <input className={s.input} value={form[k]} onChange={set(k)} {...extra} />
    </label>
  );

  return (
    <>
      <button type="button" title="New client" aria-label="New client" onClick={() => setOpen(true)} className="p-1.5 rounded-lg bg-blue-600 hover:bg-blue-700 text-white"><Plus size={14} /></button>
      {open && createPortal(
        <div className="fixed inset-0 z-[1200] bg-slate-900/60 flex items-center justify-center p-3" role="dialog" aria-modal="true" aria-label="Add a new client">
          <form onSubmit={save} className={`w-full max-w-[440px] max-h-[92vh] flex flex-col border shadow-xl ${s.card}`}>
            <div className="flex items-center justify-between px-3 h-10 text-white" style={{ background: NAVY }}>
              <span className="text-[13px] font-semibold">Add a new client</span>
              <button type="button" onClick={close} aria-label="Close"><X className="w-4 h-4" /></button>
            </div>
            <div className="p-3 space-y-2 overflow-y-auto">
              {field('Name', 'company_name', { autoFocus: true })}
              <label className="block">
                <span className={`block text-[11.5px] font-semibold mb-0.5 ${s.muted}`}>Type</span>
                <select className={s.input} value={form.client_type} onChange={set('client_type')}>{TYPES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select>
              </label>
              {field('Address', 'address')}
              <div className="grid grid-cols-2 gap-2">
                {field('Email (optional)', 'email', { type: 'email' })}
                {field('Phone (optional)', 'phone', { inputMode: 'tel' })}
              </div>
              {error && <p role="alert" className="text-[12px] border border-red-300 bg-red-50 text-red-800 px-2.5 py-1.5">{error}</p>}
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
