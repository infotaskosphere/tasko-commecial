/**
 * Settings → Google Drive.
 *
 * One place to connect the organisation's Google Drive. Every module saves
 * to it (no module has its own Drive connection). Users can also connect a
 * personal Drive here for their own browsing.
 */
import React from 'react';
import { HardDrive } from 'lucide-react';
import DriveIntegrations from '@/components/DriveIntegrations';
import { useDark } from '@/hooks/useDark';
import { PageHeader } from '@/components/layout/PageHeader';

const USED_BY = [
  'Finix — invoices, quotations & billing PDFs',
  'ClientSync — client documents',
  'Client portal — files shared with clients',
  'Backup & Restore — backups',
];

export default function OrganisationDriveSettings() {
  const isDark = useDark();
  return (
    <div className="w-full min-w-0 space-y-4">
      <PageHeader
        icon={HardDrive}
        eyebrow="Settings"
        title="Google Drive"
        subtitle="Connect once here — every module saves to this Drive."
      />
      <div className={`rounded-2xl border px-4 py-3 flex flex-wrap items-center gap-2 ${isDark ? 'bg-slate-800 border-slate-700' : 'bg-white border-slate-200'}`}>
        <span className={`text-xs font-semibold ${isDark ? 'text-slate-400' : 'text-slate-500'}`}>Used by:</span>
        {USED_BY.map((m) => (
          <span key={m} className={`rounded-full px-2.5 py-0.5 text-[11px] font-semibold ${isDark ? 'bg-slate-700 text-slate-300' : 'bg-slate-100 text-slate-600'}`}>{m}</span>
        ))}
      </div>
      <DriveIntegrations isDark={isDark} />
    </div>
  );
}
