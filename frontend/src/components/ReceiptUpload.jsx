import React, { useEffect, useMemo, useRef, useState } from 'react';
import { AlertTriangle, CheckCircle2, Copy, FileText, Loader2, Plus, Receipt, Upload, UserPlus, X } from 'lucide-react';
import { toast } from 'sonner';
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import SearchableSelect from '@/components/ui/SearchableSelect';
import api from '@/lib/api';

/**
 * MCA payment receipts: choose the PDFs, check what was read, add the fees.
 * The server reads and matches (backend/compliance_receipts.py); nothing is saved until the person presses Add.
 *
 * ReceiptUploadPanel  the body and footer, for use inside a pop-up
 *   complianceId, clientId   where the upload was opened from (optional)
 *   clients                  [{id, name}]; fetched when not given
 *   onSaved(result)          after at least one receipt was added
 *   onClose()
 * ReceiptUploadDialog  the same in its own pop-up (adds open, onOpenChange, title)
 */
const MAX_FILES = 40;
const rupees = (n) => `₹${Number(n || 0).toLocaleString('en-IN', { maximumFractionDigits: 2 })}`;
const STATUS = {
  ready: { label: 'Ready', cls: 'bg-emerald-50 text-emerald-700 border-emerald-200', bar: '#1FAF5A', Icon: CheckCircle2 },
  check: { label: 'Please check', cls: 'bg-amber-50 text-amber-700 border-amber-200', bar: '#F59E0B', Icon: AlertTriangle },
  duplicate: { label: 'Already added', cls: 'bg-slate-100 text-slate-500 border-slate-200', bar: '#94a3b8', Icon: Copy },
  unreadable: { label: 'Not read', cls: 'bg-red-50 text-red-600 border-red-200', bar: '#EF4444', Icon: FileText },
};
const FIRST = { check: 0, unreadable: 1, ready: 2, duplicate: 3 }; // questions on top
const clientType = (name) => (/\bLLP\b/i.test(name) ? 'llp' : /PRIVATE|PVT/i.test(name) ? 'pvt_ltd' : 'public_ltd');
const whyNot = (r) => (!r.client_id ? 'Pick the client' : !String(r.srn).trim() ? 'Type the SRN'
  : !(Number(r.amount) > 0) ? 'Type the amount' : !r.payment_date ? 'Pick the payment date' : '');
const label = 'block text-[10px] font-bold uppercase tracking-wider text-slate-400 mb-1';

function ReceiptRow({ row, clientOptions, loadingClients, busy, onChange, onClient, onNewClient }) {
  const look = STATUS[row.saved ? 'ready' : row.status] || STATUS.check;
  const missing = whyNot(row);
  const places = [{ value: 'direct', label: 'Direct payment', sublabel: 'not linked to a compliance' },
    ...row.places.map(p => ({ value: p.assignment_id, label: [p.name, p.fy_year && `FY ${p.fy_year}`, p.period_label].filter(Boolean).join(' · ') }))];
  const offers = row.client_id ? [] : row.candidates;
  const open = row.on && !row.saved && (row.open || row.status !== 'ready' || !!row.error || !!missing);
  const place = places.find(p => p.value === row.place)?.label;
  const client = clientOptions.find(c => c.value === row.client_id)?.label;
  return (
    <div className="border border-slate-200 bg-white" style={{ borderLeft: `4px solid ${look.bar}`, opacity: row.status === 'duplicate' ? 0.72 : 1 }}>
      <div className="flex items-center gap-3 px-4 py-2.5">
        <input type="checkbox" checked={!!row.on} disabled={busy || row.saved || row.status === 'duplicate'}
          onChange={e => onChange({ on: e.target.checked })} aria-label={`Add receipt ${row.srn || row.file}`} className="h-4 w-4 flex-shrink-0 accent-[#1F6FB2]" />
        <div className="min-w-0 flex-1">
          <p className="truncate text-sm font-bold text-slate-800" title={row.company}>{row.company || row.file}</p>
          <p className="truncate text-[11px] text-slate-500">
            {[row.form && `${row.form}`, row.cin, row.paid_at && `Paid ${row.paid_at.slice(0, 10)}`, row.additional > 0 && `includes ${rupees(row.additional)} additional fee`, row.file].filter(Boolean).join('  ·  ')}
          </p>
        </div>
        {row.on && !open && !row.saved && (
          <span className="flex min-w-0 max-w-[300px] items-center gap-2 text-xs">
            <span className="min-w-0 truncate font-semibold text-slate-700" title={`${client || ''} → ${place}`}>→ {place}</span>
            <button type="button" onClick={() => onChange({ open: true })} className="flex-shrink-0 font-bold text-blue-600 hover:underline">Change</button>
          </span>
        )}
        <span className="font-mono text-xs font-semibold text-slate-600">{row.status !== 'unreadable' && row.srn}</span>
        <span className="w-16 text-right text-sm font-bold text-slate-800">{row.amount ? rupees(row.amount) : ''}</span>
        <span className={`inline-flex w-[116px] flex-shrink-0 items-center justify-center gap-1 border px-2 py-1 text-[11px] font-bold ${look.cls}`}>
          <look.Icon className="h-3 w-3" />{row.saved ? 'Added' : look.label}
        </span>
      </div>

      {(row.notes.length > 0 || row.error) && !row.saved && (
        <p className={`px-4 pb-2 pl-11 text-xs font-medium ${row.error ? 'text-red-600' : row.status === 'duplicate' ? 'text-slate-500' : 'text-amber-700'}`}>{row.error || row.notes.join(' ')}</p>
      )}

      {open && (
        <div className="grid grid-cols-12 gap-3 border-t border-slate-100 bg-slate-50/70 px-4 py-3 pl-11">
          <div className="col-span-12 md:col-span-5">
            <span className={label}>Add to client</span>
            {offers.length > 0 && (
              <div className="mb-1.5 flex flex-wrap gap-1.5">
                {offers.slice(0, 3).map(c => (
                  <button key={c.id} type="button" onClick={() => onClient(c.id)} title={c.cin || 'No CIN saved on this client'}
                    className="border border-amber-300 bg-amber-50 px-2 py-1 text-left text-[11px] font-semibold text-amber-800 hover:bg-amber-100">{c.name}</button>
                ))}
              </div>
            )}
            <SearchableSelect options={clientOptions} value={row.client_id || ''} onChange={onClient} loading={loadingClients} placeholder="Select client…" />
            {!row.client_id && row.company && row.cin.length > 8 && (
              <button type="button" onClick={onNewClient} disabled={busy} className="mt-1.5 inline-flex items-center gap-1 text-[11px] font-bold text-blue-600 hover:underline">
                <UserPlus className="h-3 w-3" /> Add as a new client
              </button>
            )}
          </div>
          <div className="col-span-12 md:col-span-3">
            <span className={label}>Goes to</span>
            <SearchableSelect options={places} value={row.place} onChange={v => onChange({ place: v })} disabled={!row.client_id} placeholder="Select…" />
          </div>
          {(row.status === 'unreadable' || row.noForm) && (
            <div className="col-span-4 md:col-span-2">
              <span className={label}>Form</span>
              <Input className="h-9 text-sm" value={row.form} onChange={e => onChange({ form: e.target.value })}
                onBlur={() => row.client_id && row.form && onClient(row.client_id)} placeholder="AOC-4" />
            </div>
          )}
          <div className="col-span-4 md:col-span-2">
            <span className={label}>SRN</span>
            <Input className="h-9 font-mono text-xs" value={row.srn} onChange={e => onChange({ srn: e.target.value.toUpperCase() })} />
          </div>
          <div className={`col-span-4 ${row.status === 'unreadable' || row.noForm ? 'md:col-span-3' : 'md:col-span-2'}`}>
            <span className={label}>Amount (₹)</span>
            <Input className="h-9 text-sm font-semibold" type="number" min="0" step="0.01" value={row.amount || ''} onChange={e => onChange({ amount: e.target.value })} />
          </div>
          {(row.status === 'unreadable' || !row.payment_date) && (
            <div className="col-span-4 md:col-span-3">
              <span className={label}>Payment date</span>
              <Input className="h-9 text-sm" type="date" value={row.payment_date || ''} onChange={e => onChange({ payment_date: e.target.value })} />
            </div>
          )}
          {missing && <p className="col-span-12 text-[11px] font-semibold text-slate-500">{missing} to add this one.</p>}
        </div>
      )}
    </div>
  );
}

export function ReceiptUploadPanel({ complianceId = null, clientId = null, clients: given = null, onSaved, onClose }) {
  const [rows, setRows] = useState([]);
  const [reading, setReading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [over, setOver] = useState(false);
  const [clients, setClients] = useState(given?.length ? given : null);
  const pick = useRef(null);

  useEffect(() => {
    if (given?.length) { setClients(given); return undefined; }
    let live = true;
    api.get('/clients').then(r => {
      const all = r.data?.clients || r.data || [];
      if (live) setClients(all.map(c => ({ id: c.id, name: c.company_name || c.name })));
    }).catch(() => live && setClients([]));
    return () => { live = false; };
  }, [given]);

  const clientOptions = useMemo(() => (clients || []).map(c => ({ value: c.id, label: c.name })), [clients]);
  const change = (key, patch) => setRows(prev => prev.map(r => (r.key === key ? { ...r, ...patch, error: '' } : r)));

  const read = async (list) => {
    const files = [...(list || [])];
    if (!files.length || reading) return;
    if (files.length > MAX_FILES) { toast.error(`Please upload up to ${MAX_FILES} receipts at a time`); return; }
    const data = new FormData();
    files.forEach(f => data.append('files', f));
    if (complianceId) data.append('compliance_id', complianceId);
    if (clientId) data.append('client_id', clientId);
    setReading(true);
    try {
      const res = await api.post('/compliance/receipts/read', data, { headers: { 'Content-Type': 'multipart/form-data' }, timeout: 300000 });
      const fresh = (res.data?.items || []).map(r => ({ ...r, noForm: !r.form, on: r.status === 'ready' || r.status === 'check' }));
      setRows(prev => {
        const have = new Set(prev.filter(r => r.srn).map(r => r.srn));
        return [...prev, ...fresh.map(r => (r.srn && have.has(r.srn) && r.status !== 'duplicate'
          ? { ...r, status: 'duplicate', on: false, notes: ['The same receipt is in this list already.'] } : r))].sort((a, b) => FIRST[a.status] - FIRST[b.status]);
      });
    } catch (e) {
      toast.error(e?.response?.data?.detail || 'The receipts could not be read. Please try again.');
    } finally { setReading(false); }
  };

  const setClient = async (row, id) => {
    change(row.key, { client_id: id, place: 'direct', places: [] });
    if (!id) return;
    try {
      const { data } = await api.post('/compliance/receipts/places', { client_id: id, form: row.form, fy_year: row.fy_year, amount: Number(row.amount) || 0, compliance_id: complianceId });
      setRows(prev => {
        const used = prev.some(r => r.key !== row.key && r.on && r.place !== 'direct' && r.place === data.place);
        return prev.map(r => (r.key === row.key ? { ...r, places: data.places, place: used ? 'direct' : data.place, notes: data.note && !used ? [data.note] : [] } : r));
      });
    } catch { /* a direct payment still works */ }
  };

  const addClient = async (row) => {
    const type = clientType(row.company);
    try {
      const { data } = await api.post('/clients', {
        company_name: row.company, client_type: type, [type === 'llp' ? 'llpin' : 'cin']: row.cin, status: 'active',
        contact_persons: [], services: [], dsc_details: [], assignments: [],
      });
      setClients(prev => [...(prev || []), { id: data.id, name: data.company_name }]);
      toast.success(`${data.company_name} added as a client`);
      setRows(prev => prev.map(r => (r.cin === row.cin && !r.client_id && !r.saved ? { ...r, client_id: data.id, place: 'direct', places: [], notes: [] } : r)));
    } catch (e) { toast.error(typeof e?.response?.data?.detail === 'string' ? e.response.data.detail : 'The client could not be added'); }
  };

  const chosen = rows.filter(r => r.on && !r.saved);
  const good = chosen.filter(r => !whyNot(r));
  const total = good.reduce((s, r) => s + (Number(r.amount) || 0), 0);
  const count = (s) => rows.filter(r => r.status === s).length;

  const save = async () => {
    if (!good.length || saving) return;
    setSaving(true);
    try {
      const { data } = await api.post('/compliance/receipts/save', {
        rows: good.map(r => ({ key: r.key, client_id: r.client_id, srn: r.srn, amount: Number(r.amount), form: r.form, payment_date: r.payment_date,
          fy_year: r.fy_year, cin: r.cin, company: r.company, normal: r.normal || 0, additional: r.additional || 0, file: r.file, place: r.place })),
      });
      const by = Object.fromEntries(data.results.map(r => [r.key, r]));
      const left = rows.filter(r => r.status !== 'duplicate' && !r.saved && (!by[r.key] || by[r.key].error));
      setRows(prev => prev.map(r => (by[r.key] ? { ...r, saved: !by[r.key].error, on: !!by[r.key].error, error: by[r.key].error || '' } : r)));
      if (data.saved) { toast.success(`${data.saved} receipt${data.saved === 1 ? '' : 's'} added`); onSaved?.(data); }
      if (data.failed) toast.error(`${data.failed} could not be added. The reason is shown on each one.`);
      if (!left.length) onClose?.();
    } catch (e) {
      toast.error(typeof e?.response?.data?.detail === 'string' ? e.response.data.detail : 'The receipts could not be added. Please try again.');
    } finally { setSaving(false); }
  };

  return (
    <>
      <div className="flex-1 space-y-3 overflow-y-auto px-6 py-4">
        <input ref={pick} type="file" accept=".pdf,.jpg,.jpeg,.png" multiple className="hidden" data-testid="receipt-files"
          onChange={e => { read(e.target.files); e.target.value = ''; }} />
        <button type="button" onClick={() => pick.current?.click()} disabled={reading}
          onDragOver={e => { e.preventDefault(); setOver(true); }} onDragLeave={() => setOver(false)}
          onDrop={e => { e.preventDefault(); setOver(false); read(e.dataTransfer.files); }}
          className={`flex w-full items-center justify-center gap-3 border-2 border-dashed px-4 text-left transition-colors ${rows.length ? 'py-3' : 'py-12'} ${over ? 'border-blue-500 bg-blue-50' : 'border-slate-300 bg-slate-50 hover:border-blue-400 hover:bg-blue-50/50'}`}>
          {reading ? <Loader2 className="h-6 w-6 flex-shrink-0 animate-spin text-blue-600" /> : <Upload className="h-6 w-6 flex-shrink-0 text-blue-600" />}
          <span>
            <span className="block text-sm font-bold text-slate-700">{reading ? 'Reading the receipts…' : rows.length ? 'Add more receipts' : 'Drop MCA receipts here, or click to choose'}</span>
            {!rows.length && <span className="block text-xs text-slate-500">One or many PDFs. The company, CIN, SRN, date and amount are read for you, and you check them before anything is saved.</span>}
          </span>
        </button>

        {rows.length > 0 && (
          <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs font-semibold text-slate-500">
            <span className="text-slate-800">{rows.length} receipt{rows.length === 1 ? '' : 's'}</span>
            {['ready', 'check', 'duplicate', 'unreadable'].filter(count).map(s => (
              <span key={s} className="inline-flex items-center gap-1.5"><span className="h-2 w-2" style={{ background: STATUS[s].bar }} />{count(s)} {STATUS[s].label.toLowerCase()}</span>
            ))}
            <button type="button" onClick={() => setRows([])} disabled={saving} className="ml-auto inline-flex items-center gap-1 text-slate-400 hover:text-red-500"><X className="h-3 w-3" />Clear list</button>
          </div>
        )}
        {rows.map(row => (
          <ReceiptRow key={row.key} row={row} clientOptions={clientOptions} loadingClients={!clients} busy={saving}
            onChange={patch => change(row.key, patch)} onClient={id => setClient(row, id)} onNewClient={() => addClient(row)} />
        ))}
        {rows.length > 0 && <div className="h-40" aria-hidden="true" />}
      </div>

      <div className="flex shrink-0 items-center justify-between gap-3 border-t border-slate-100 bg-slate-50/60 px-6 py-3">
        <Button variant="outline" size="sm" onClick={onClose} disabled={saving}>{rows.some(r => r.saved) ? 'Close' : 'Cancel'}</Button>
        <div className="flex items-center gap-4">
          {chosen.length > good.length && <span className="text-xs font-semibold text-amber-700">{chosen.length - good.length} still need{chosen.length - good.length === 1 ? 's' : ''} your answer</span>}
          <Button size="sm" onClick={save} disabled={!good.length || saving || reading} style={{ background: 'linear-gradient(135deg,#0D3B66,#1F6FB2)', color: '#fff' }}>
            {saving ? <Loader2 className="mr-1.5 h-3.5 w-3.5 animate-spin" /> : <Plus className="mr-1.5 h-3.5 w-3.5" />}
            {good.length ? `Add ${good.length} receipt${good.length === 1 ? '' : 's'} · ${rupees(total)}` : 'Add receipts'}
          </Button>
        </div>
      </div>
    </>
  );
}

export function ReceiptUploadDialog({ open, onOpenChange, title = 'Upload Receipt', ...panel }) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="flex max-h-[90vh] w-full max-w-5xl flex-col overflow-hidden p-0">
        <DialogHeader icon={Receipt} eyebrow="Government fee" className="shrink-0">
          <DialogTitle>{title}</DialogTitle>
          <DialogDescription>The company, CIN, SRN and amount are read from each receipt. Nothing is saved until you press Add.</DialogDescription>
        </DialogHeader>
        {open && <ReceiptUploadPanel {...panel} onClose={() => onOpenChange(false)} />}
      </DialogContent>
    </Dialog>
  );
}
