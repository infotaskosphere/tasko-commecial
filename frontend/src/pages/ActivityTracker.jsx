/**
 * Taskosphere → Activity Tracker: Team Activity, Reports and Documents on one page.
 *
 * One standard blue header, the two tabs below it. Team Activity (login sessions, apps, websites, USB / DSC and
 * productivity from the desktop agent, per person and date, with PDF export) and Reports (task / attendance /
 * performance analytics with CSV / PDF export and the layout customiser) are the same pages as before, embedded
 * here; Reports puts its company / user pickers and export buttons in this header.
 *
 * Access: admins, and users their admin granted Team Activity (can_view_staff_activity) or Reports
 * (can_view_reports) — each tab shows only with its permission. Licensee workspaces get both with Taskosphere.
 * A granted user's Team Activity covers themselves plus the people listed under Cross Visibility → Activity.
 */
import React, { Suspense, lazy, useEffect, useMemo, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { Activity, BarChart3, FileText, Users } from 'lucide-react';
import { useAuth } from '@/contexts/AuthContext';
import { useDark } from '@/hooks/useDark';
import { hasEffectivePermission, isCommercialTenant } from '@/lib/commercialPermissionMatrix';
import { PageHeader } from '@/components/layout/PageHeader';
import { MiniLoader } from '@/components/ui/GifLoader.jsx';

const StaffActivity = lazy(() => import('./StaffActivity.jsx'));
const Reports = lazy(() => import('./Reports.jsx'));
const DocumentsLog = lazy(() => import('@/components/activity/DocumentsLog.jsx'));

const TABS = [
  { id: 'team', label: 'Team Activity', icon: Users, flag: 'can_view_staff_activity',
    subtitle: 'Login sessions, apps, websites, devices and productivity for each team member — pick a person on the left.' },
  { id: 'reports', label: 'Reports', icon: BarChart3, flag: 'can_view_reports',
    subtitle: 'Live metrics from tasks, attendance and performance — rankings, trends and exports.' },
  { id: 'documents', label: 'Documents', icon: FileText, flag: 'can_view_staff_activity',
    subtitle: 'The documents each person has downloaded or printed from the app, and for which company.' },
];

export default function ActivityTracker() {
  const { user, isPlatformOwner } = useAuth();
  const dark = useDark();
  const [params, setParams] = useSearchParams();
  const [actionsEl, setActionsEl] = useState(null);

  const tabs = useMemo(() => {
    const isAdmin = String(user?.role || '').toLowerCase() === 'admin';
    if (isPlatformOwner && isAdmin) return TABS;
    if (isCommercialTenant(user)) return TABS.filter((t) => hasEffectivePermission(user, t.flag));
    return isAdmin ? TABS : TABS.filter((t) => user?.permissions?.[t.flag] === true);
  }, [user, isPlatformOwner]);

  const requested = params.get('tab');
  const tab = tabs.find((t) => t.id === requested) || tabs[0];
  useEffect(() => {
    if (tab && requested !== tab.id) setParams({ tab: tab.id }, { replace: true });
  }, [tab, requested, setParams]);

  if (!tab) return null; // the route gate already sends users without either permission elsewhere

  return (
    <div className="w-full min-w-0 space-y-4">
      <PageHeader
        icon={Activity}
        eyebrow="Taskosphere"
        title="Activity Tracker"
        subtitle={tab.subtitle}
      >
        {tab.id === 'reports' && <div ref={setActionsEl} className="contents" />}
      </PageHeader>

      {tabs.length > 1 && (
        <div className={`grid grid-flow-col auto-cols-fr border overflow-hidden shadow-sm ${dark ? 'bg-slate-800 border-slate-700' : 'bg-white border-slate-200'}`}
          role="tablist">
          {tabs.map((t) => {
            const on = t.id === tab.id;
            return (
              <button key={t.id} role="tab" aria-selected={on} onClick={() => setParams({ tab: t.id })}
                className={`flex items-center justify-center gap-2 h-11 px-3 text-sm font-semibold whitespace-nowrap transition-colors border-r last:border-r-0 ${dark ? 'border-slate-700' : 'border-slate-200'} ${
                  on ? 'text-white' : dark ? 'text-slate-300 hover:bg-slate-700' : 'text-slate-600 hover:bg-slate-50'}`}
                style={on ? { background: '#0D3B66' } : undefined}>
                <t.icon className="w-4 h-4" />{t.label}
              </button>
            );
          })}
        </div>
      )}

      <Suspense fallback={<MiniLoader height={400} />}>
        {tab.id === 'team' ? <StaffActivity embedded />
          : tab.id === 'documents' ? <DocumentsLog />
            : actionsEl && <Reports actionsTarget={actionsEl} />}
      </Suspense>
    </div>
  );
}
