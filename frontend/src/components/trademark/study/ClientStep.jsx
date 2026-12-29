// Step 1: who the report is for, and the firm's branding on it.
import React, { useState } from 'react';
import { ChevronRight, UserPlus } from 'lucide-react';
import { toast } from 'sonner';
import api from '@/lib/api';
import { NAVY, styles } from '@/components/roc/pvt/ui';
import CloseButton from './CloseButton';

export const TWO_LINES = { height: 52, minHeight: 52 };
export const CLIENT_TYPES = [['proprietor', 'Individual / Proprietor'], ['partnership', 'Partnership firm'], ['llp', 'LLP'],
  ['pvt_ltd', 'Private Limited'], ['public_ltd', 'Public Limited'], ['section_8', 'Section 8 Company'], ['huf', 'HUF'], ['trust', 'Trust / Society'], ['other', 'Other']];

export default function ClientStep({ isDark, who, setWho, users, known, onClientSaved, brandingCard, onNext, onClose, busy }) {
  const s = styles(isDark);
  const [saving, setSaving] = useState(false);
  const set = (key) => (e) => setWho((w) => ({ ...w, [key]: e.target.value }));
  const label = `block text-[11px] font-semibold uppercase tracking-wide mb-1 ${s.muted}`;
  const name = who.client_name.trim();

  // a name that is only typed stays on this report; this puts it in the client list as well
  const addToClients = async () => {
    setSaving(true);
    try {
      const type = CLIENT_TYPES.find(([, text]) => text === who.client_type)?.[0] || 'proprietor';
      const { data } = await api.post('/clients', { company_name: name, client_type: type, phone: who.client_mobile.trim() || undefined, address: who.address.trim() || undefined });
      onClientSaved(data);
      toast.success(`${data.company_name} added to the client list.`);
    } catch (e) {
      const d = e?.response?.data?.detail;
      toast.error(typeof d === 'string' ? d : 'The client could not be saved.');
    } finally { setSaving(false); }
  };

  const field = (key, text, more = {}, span = false) => (
    <label className={span ? 'sm:col-span-2 block' : 'block'}>
      <span className={label}>{text}</span>
      <input className={s.input} value={who[key]} onChange={set(key)} {...more} />
    </label>
  );

  return (
    <div className="space-y-3">
      <div className="grid gap-3 xl:grid-cols-2 items-start">
        <section className={`border rounded-xl p-4 min-w-0 ${s.card}`}>
          <h3 className={`text-sm font-semibold mb-3 ${s.text}`}>Applicant</h3>
          <div className="grid gap-3 sm:grid-cols-2">
            {field('client_name', 'Name of the applicant', { maxLength: 160, placeholder: 'Pick a client on the left, or type a name', 'data-testid': 'study-client' }, true)}
            <label className="block"><span className={label}>Applicant type</span>
              <select className={s.input} value={who.client_type} onChange={set('client_type')}>
                <option value="">Choose…</option>
                {CLIENT_TYPES.map(([id, text]) => <option key={id} value={text}>{text}</option>)}
              </select>
            </label>
            {field('report_date', 'Report date', { type: 'date' })}
            <label className="sm:col-span-2 block"><span className={label}>Address</span>
              <textarea className={`${s.input} py-1 resize-none`} style={TWO_LINES} maxLength={300} value={who.address} onChange={set('address')} />
            </label>
            {field('contact_person', 'Contact person', { maxLength: 120 })}
            {field('client_mobile', 'Mobile', { maxLength: 40, inputMode: 'tel' })}
            <label className="sm:col-span-2 block"><span className={label}>Prepared by</span>
              <select className={s.input} value={who.prepared_by} onChange={set('prepared_by')}>
                <option value="">Select person (optional)</option>
                {users.map((u) => <option key={u.id} value={u.full_name}>{u.full_name}</option>)}
              </select>
            </label>
          </div>
          {!known && name.length >= 3 && (
            <div className="flex flex-wrap items-center gap-2 mt-3">
              <button type="button" className={s.btn} disabled={saving} onClick={addToClients}><UserPlus className="w-3.5 h-3.5" />{saving ? 'Saving…' : 'Save to client list'}</button>
              <span className={`text-[11.5px] ${s.muted}`}>Not saved: this name is used on this report only.</span>
            </div>
          )}
        </section>
        {brandingCard}
      </div>
      <div className="flex justify-end gap-2">
        <button type="button" className={s.primary} style={{ background: NAVY }} onClick={onNext}>Next: Brand and classes<ChevronRight className="w-3.5 h-3.5" /></button>
        <CloseButton className={s.btn} disabled={!!busy} onClick={onClose} />
      </div>
    </div>
  );
}
