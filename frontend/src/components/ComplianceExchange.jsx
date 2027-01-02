/* Compliance Tracker: who referred a client and who audits it, and the full tracker as one Excel file. */
import { createPortal } from 'react-dom';
import React, { useRef, useState } from 'react';
import { Download, Loader2, Upload } from 'lucide-react';
import { toast } from 'sonner';
import api from '@/lib/api';

/** Line under a client's name. */
export function PartyLine({ client, muted }) {
  if (!client?.referred_by && !client?.auditor) return null;
  return (
    <p className="text-[10px] leading-4 truncate" style={{ color: muted }}
      title={[client.referred_by && `Referred by ${client.referred_by}`, client.auditor && `Auditor ${client.auditor}`].filter(Boolean).join(' · ')}>
      {client.referred_by && <span>Ref: <b className="font-semibold">{client.referred_by}</b></span>}
      {client.referred_by && client.auditor && <span> · </span>}
      {client.auditor && <span>Auditor: <b className="font-semibold">{client.auditor}</b></span>}
    </p>
  );
}

export function PartySelect({ label, value, onChange, options, isDark }) {
  const on = value !== '';
  return (
    <select value={value} onChange={(e) => onChange(e.target.value)} aria-label={`Filter by ${label}`}
      className="px-3 py-1.5 border rounded-xl text-sm font-semibold focus:outline-none focus:ring-2 focus:ring-blue-500 cursor-pointer max-w-[190px]"
      style={{
        backgroundColor: on ? (isDark ? '#1e3a5f' : '#eff6ff') : (isDark ? '#1e293b' : '#f8fafc'),
        borderColor: on ? '#1F6FB2' : (isDark ? '#334155' : '#e2e8f0'),
        color: on ? (isDark ? '#bfdbfe' : '#1F6FB2') : (isDark ? '#cbd5e1' : '#374151'),
      }}>
      <option value="">{`All ${label}`}</option>
      {[...new Set([...(value ? [value] : []), ...(options || [])])].map((name) => <option key={name} value={name}>{name}</option>)}
    </select>
  );
}

const buttonStyle = (isDark) => ({
  backgroundColor: isDark ? '#1e293b' : '#f8fafc', borderColor: isDark ? '#334155' : '#e2e8f0', color: isDark ? '#cbd5e1' : '#374151',
});
const BUTTON = 'flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-sm font-semibold border hover:opacity-80 disabled:opacity-50';

export function ExportTrackerButton({ complianceId, label = 'Export', isDark }) {
  const [busy, setBusy] = useState(false);
  const run = async () => {
    setBusy(true);
    try {
      const res = await api.get('/compliance/export-full', {
        params: complianceId ? { compliance_id: complianceId } : {}, responseType: 'blob', timeout: 120000,
      });
      const url = URL.createObjectURL(res.data);
      const link = document.createElement('a');
      link.href = url;
      link.download = `compliance-tracker-${new Date().toISOString().slice(0, 10)}.xlsx`;
      document.body.appendChild(link);
      link.click();
      link.remove();
      setTimeout(() => URL.revokeObjectURL(url), 2000);
      toast.success('Compliance tracker exported');
    } catch {
      toast.error('Export failed');
    } finally {
      setBusy(false);
    }
  };
  return (
    <button type="button" onClick={run} disabled={busy} className={BUTTON} style={buttonStyle(isDark)}>
      {busy ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Download className="w-3.5 h-3.5" />}{label}
    </button>
  );
}

export function ImportTrackerButton({ onDone, isDark }) {
  const input = useRef(null);
  const [busy, setBusy] = useState(false);
  const run = async (event) => {
    const file = event.target.files?.[0];
    event.target.value = '';
    if (!file) return;
    setBusy(true);
    try {
      const form = new FormData();
      form.append('file', file);
      const { data: r } = await api.post('/compliance/import-full', form, {
        headers: { 'Content-Type': 'multipart/form-data' }, timeout: 300000,
      });
      const part = (name, label) => `${label}: ${r[`${name}_added`]} added, ${r[`${name}_updated`]} updated`
        + (r[`${name}_kept`] ? `, ${r[`${name}_kept`]} kept (newer here)` : '');
      toast.success('Tracker imported', {
        duration: 15000,
        description: [part('compliances', 'Compliances'), part('clients', 'Client rows'), part('comments', 'Comments'),
          part('fees', 'Govt fees'),
          r.clients_not_in_db_count ? `${r.clients_not_in_db_count} client name(s) are not in your client list yet` : '']
          .filter(Boolean).join('. '),
      });
      onDone?.();
    } catch (err) {
      const detail = err?.response?.data?.detail;
      toast.error(typeof detail === 'string' ? detail : 'Import failed');
    } finally {
      setBusy(false);
    }
  };
  return (
    <>
      {/* Rendered outside the page header so header styles can never show it. */}
      {typeof document !== 'undefined' && createPortal(
        <input ref={input} type="file" accept=".xlsx" onChange={run} hidden style={{ display: 'none' }} data-testid="tracker-import-file" />,
        document.body,
      )}
      <button type="button" onClick={() => input.current?.click()} disabled={busy} className={BUTTON} style={buttonStyle(isDark)}>
        {busy ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Upload className="w-3.5 h-3.5" />}Import full tracker
      </button>
    </>
  );
}
