// The details of one LexDraft paper: each party, then the facts printed on it. A client's name fills that party.
import React from 'react';
import { styles } from '@/components/roc/pvt/ui';

const TYPE_OF = {
  pvt_ltd: 'Company', public_ltd: 'Company', section_8: 'Company', opc: 'Company', llp: 'LLP', partnership: 'Partnership firm',
  proprietor: 'Proprietorship', trust: 'Trust', society: 'Society', individual: 'Individual', huf: 'Individual',
};

export function partyFromClient(client) {
  const type = TYPE_OF[String(client.client_type || '').toLowerCase()] || 'Individual';
  const address = [client.address, client.city, client.state, client.pincode].map((x) => String(x || '').trim()).filter(Boolean);
  // the state or PIN is often already inside the address line
  const whole = address.filter((x, i) => i === 0 || !address[0].toLowerCase().includes(x.toLowerCase())).join(', ');
  const contact = client.contact_persons?.find((p) => p?.name)?.name || client.proprietor_name || '';
  return { name: client.company_name || '', type, address: whole, representative: type === 'Individual' ? '' : contact };
}

export default function DraftForm({ draft, partyTypes, clients, values, parties, setValue, setParty, isDark }) {
  const s = styles(isDark);
  const label = `block mb-0.5 ${s.muted}`;
  const typed = (role, name) => {
    const client = clients.find((c) => String(c.company_name || '').toLowerCase() === name.trim().toLowerCase());
    setParty(role, client ? partyFromClient(client) : { name });
  };

  return (
    <div className="space-y-3">
      <datalist id="lexdraft-clients">{clients.map((c) => <option key={c.id} value={c.company_name} />)}</datalist>
      {draft.parties.map((role) => {
        const party = parties[role.key] || {};
        const type = party.type || 'Individual';
        const box = (field, text, extra = {}) => (
          <label className="block">
            <span className={label}>{text}</span>
            <input className={s.input} value={party[field] || ''} onChange={(e) => setParty(role.key, { [field]: e.target.value })} {...extra} />
          </label>
        );
        return (
          <fieldset key={role.key} className={`border p-2 space-y-1.5 ${s.line}`}>
            <legend className={`px-1 text-[12px] font-semibold ${s.text}`}>{role.label}</legend>
            {box('name', 'Name (type it, or pick a client)', { list: 'lexdraft-clients', onChange: (e) => typed(role.key, e.target.value), autoComplete: 'off' })}
            <label className="block">
              <span className={label}>Kind</span>
              <select className={s.input} value={type} onChange={(e) => setParty(role.key, { type: e.target.value })}>
                {partyTypes.map((t) => <option key={t} value={t}>{t}</option>)}
              </select>
            </label>
            {type === 'Individual' ? (
              <div className="grid grid-cols-[minmax(0,1fr)_72px] gap-1.5">
                {box('parent', 'Son / daughter / wife of')}
                {box('age', 'Age', { inputMode: 'numeric' })}
              </div>
            ) : box('representative', 'Who signs for it')}
            <label className="block">
              <span className={label}>Address</span>
              <textarea className={`${s.input} !h-auto !min-h-0`} rows={2} value={party.address || ''} onChange={(e) => setParty(role.key, { address: e.target.value })} />
            </label>
          </fieldset>
        );
      })}

      {draft.fields.map((f) => (
        <label key={f.key} className="block">
          <span className={label}>{f.label}</span>
          {f.kind === 'long' ? (
            <textarea className={`${s.input} !h-auto !min-h-0`} rows={2} value={values[f.key] ?? f.default} onChange={(e) => setValue(f.key, e.target.value)} />
          ) : (
            <input className={s.input} type={f.kind === 'date' ? 'date' : 'text'} value={values[f.key] ?? f.default} onChange={(e) => setValue(f.key, e.target.value)} />
          )}
        </label>
      ))}

      {draft.note && <p className="border border-amber-300 bg-amber-50 text-amber-900 px-2 py-1.5 text-[11.5px]">{draft.note}</p>}
      <p className={`text-[11px] ${s.muted}`}>A starting draft, not legal advice. Read it through and have it checked before it is signed. Nothing typed here is saved.</p>
    </div>
  );
}
