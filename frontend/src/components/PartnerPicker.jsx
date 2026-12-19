// "Referred By" / "Auditor" field backed by Admin → Business Partners.
// Type to search the partner list, or type a new name: it is added to the list when the form is saved
// (call addPartner from the save handler) or straight away with the "+ Add" link.
import React, { useId, useMemo } from 'react';
import { Plus } from 'lucide-react';
import { usePartners, addPartner } from '@/lib/businessPartners';

export default function PartnerPicker({
  role = 'referrer', value, onChange, className = '', placeholder, allowOurClient = false, disabled = false, id, inputProps = {},
}) {
  const partners = usePartners(role);
  const listId = useId().replace(/:/g, '');
  const v = String(value || '');
  const known = useMemo(() => {
    const t = v.trim().toLowerCase();
    return !t || (allowOurClient && t === 'our client') || partners.some((p) => p.name.toLowerCase() === t);
  }, [v, partners, allowOurClient]);
  const pick = (name) => {
    const p = partners.find((x) => x.name.toLowerCase() === String(name || '').trim().toLowerCase());
    onChange?.(p ? p.name : name, p || null);
  };
  return (
    <div className="w-full">
      <input
        id={id}
        list={listId}
        value={v}
        disabled={disabled}
        onChange={(e) => pick(e.target.value)}
        placeholder={placeholder || (role === 'auditor' ? 'Choose or type auditor' : 'Choose or type referrer')}
        autoComplete="off"
        className={className || 'flex h-10 w-full rounded-md border border-input bg-background px-3 py-2 text-sm'}
        {...inputProps}
      />
      <datalist id={listId}>
        {allowOurClient && <option value="Our Client" />}
        {partners.map((p) => (
          <option key={p.id || p.name} value={p.name}>{[p.firm_name, p.phone].filter(Boolean).join(' · ')}</option>
        ))}
      </datalist>
      {!known && (
        <button
          type="button"
          onClick={async () => { const p = await addPartner(v, role); if (p) onChange?.(p.name, p); }}
          className="mt-1 inline-flex items-center gap-1 text-[11px] font-semibold text-violet-600 hover:underline"
        >
          <Plus className="h-3 w-3" />Add “{v.trim()}” to Business Partners as {role === 'auditor' ? 'auditor' : 'referrer'}
        </button>
      )}
    </div>
  );
}
