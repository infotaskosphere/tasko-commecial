// RecordsDashboard.jsx — Records ▸ Dashboard (ClientSync)
// A calm overview of the Records module: four things that need attention, two
// donut charts (DSC health, document status), one short action list and the module shortcuts with their counts.
import React, { useEffect, useMemo, useState } from 'react';
import {
  FileText, Users, KeyRound, Archive, AlertTriangle, Clock, UserPlus,
  ShieldCheck, MapPin, PieChart, CheckCircle2,
} from 'lucide-react';
import api from '@/lib/api';
import useDark from '@/hooks/useDark';
import { useAuth } from '@/contexts/AuthContext.jsx';
import { HubBanner, HUB_COLORS, extractCount } from '@/components/SectionHub.jsx';
import {
  DashSection, KpiTile, DashPanel, PanelFoot, DashRow, LeadIcon, EmptyState, SkeletonRows,
  StatStrip, DonutChart,
} from '@/components/hub/DashboardKit.jsx';

const MODULES = [
  {
    path: '/dsc', icon: FileText, label: 'DSC Register',
    description: 'Track digital signature certificates, expiry dates and custodians.',
    color: HUB_COLORS.mediumBlue, permission: 'can_view_all_dsc', countKey: 'dsc',
  },
  {
    path: '/documents', icon: Archive, label: 'Document Register',
    description: 'Central register of client documents received and returned.',
    color: '#F59E0B', permission: 'can_view_documents', countKey: 'documents',
  },
  {
    path: '/clients', icon: Users, label: 'Clients',
    description: 'Master list of every client, their groups, contacts and status.',
    color: HUB_COLORS.emeraldGreen, countKey: 'clients',
  },
  {
    path: '/passwords', icon: KeyRound, label: 'Password Vault',
    description: 'Securely store and retrieve client portal credentials.',
    color: '#7C3AED', permission: 'can_view_passwords', countKey: 'passwords',
  },
  {
    path: '/client-approvals', icon: UserPlus, label: 'Client Approvals',
    description: 'New clients added by the team, waiting for an admin to approve them.',
    color: '#EC4899', countKey: 'pending',
  },
];

const daysLeft = (d) => {
  if (!d) return null;
  const t = new Date(d).getTime();
  if (Number.isNaN(t)) return null;
  return Math.ceil((t - Date.now()) / 86_400_000);
};

const fmtDate = (d) => {
  if (!d) return '—';
  const dt = new Date(d);
  return Number.isNaN(dt.getTime())
    ? String(d).slice(0, 10)
    : dt.toLocaleDateString(undefined, { day: '2-digit', month: 'short', year: '2-digit' });
};

/* ── Page ──────────────────────────────────────────────────────────────── */

export default function RecordsDashboard() {
  const isDark = useDark();
  const { user, hasPermission } = useAuth();
  const [loading, setLoading] = useState(true);
  const [counts, setCounts] = useState({});
  const [dscList, setDscList] = useState([]);
  const [docList, setDocList] = useState([]);
  const [pendingList, setPendingList] = useState([]);

  const canSee = (m) => {
    if (!m.permission) return true;
    if (user?.role === 'admin') return true;
    return hasPermission(m.permission);
  };
  const visibleModules = MODULES.filter(canSee);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      setLoading(true);
      const passwordsCountRequest = api
        .get('/passwords/stats', { _silent: true })
        .catch(() =>
          api
            .get('/passwords', { params: { limit: 500 }, _silent: true })
            .catch(() => ({ data: null }))
        );

      const requests = {
        dsc:       api.get('/dsc', { params: { limit: 500 }, _silent: true }),
        documents: api.get('/documents', { _silent: true }),
        // True totals from the server (the lists themselves are capped / paged).
        documentsCount: api.get('/documents/count', { _silent: true }),
        clients:   api.get('/clients/count', { _silent: true }),
        passwords: passwordsCountRequest,
        pending:   api.get('/clients/pending', { _silent: true }),
      };
      const keys = Object.keys(requests);
      const results = await Promise.allSettled(keys.map((k) => requests[k]));
      if (cancelled) return;
      const next = {};
      const payloads = {};
      results.forEach((r, i) => {
        const key = keys[i];
        if (r.status === 'fulfilled') {
          const data = r.value?.data;
          payloads[key] = data;
          next[key] = extractCount(
            data,
            key === 'clients' || key === 'pending' || key === 'passwords' ? 'total' : undefined
          );
        } else {
          next[key] = null;
        }
      });
      const asArray = (d) => (Array.isArray(d) ? d : d?.items || d?.results || d?.data || []);
      setDscList(asArray(payloads.dsc));
      setDocList(asArray(payloads.documents));
      setPendingList(asArray(payloads.pending));
      if (typeof payloads.documentsCount?.total === 'number') next.documents = payloads.documentsCount.total;
      delete next.documentsCount;
      setCounts(next);
      setLoading(false);
    })();
    return () => { cancelled = true; };
  }, []);

  const fmt = (v) => (v === null || v === undefined ? '—' : v);

  const dscInsight = useMemo(() => {
    const withDays = dscList
      .map((d) => ({ ...d, _days: daysLeft(d.expiry_date) }))
      .filter((d) => d._days !== null);
    const expired = withDays.filter((d) => d._days < 0);
    const expiring30 = withDays.filter((d) => d._days >= 0 && d._days <= 30);
    const expiring90 = withDays.filter((d) => d._days > 30 && d._days <= 90);
    const urgent = [...expired, ...expiring30].sort((a, b) => a._days - b._days);

    return { expired, expiring30, expiring90, urgent, counted: withDays.length, healthy: withDays.length - expired.length - expiring30.length - expiring90.length };
  }, [dscList]);

  const docInsight = useMemo(() => {
    const byStatus = {};
    docList.forEach((d) => {
      const s = d.current_status || 'Unknown';
      byStatus[s] = (byStatus[s] || 0) + 1;
    });
    const sorted = (obj) => Object.entries(obj).sort((a, b) => b[1] - a[1]);
    // Colour follows the status itself, so it never changes when the counts do.
    const statusColor = (name) => {
      const n = name.toLowerCase();
      if (n.includes('out')) return { color: '#F59E0B', ink: '#1E293B' };
      if (n.includes('return')) return { color: '#0D9488', ink: '#fff' };
      if (n.includes('in')) return { color: '#2563EB', ink: '#fff' };
      return { color: '#7C3AED', ink: '#fff' };
    };
    const statusParts = sorted(byStatus).slice(0, 4).map(([label, value]) => ({ label, value, ...statusColor(label) }));
    const rest = sorted(byStatus).slice(4).reduce((a, [, v]) => a + v, 0);
    if (rest > 0) statusParts.push({ label: 'Other', value: rest, color: '#94A3B8', ink: '#1E293B' });
    const outside = docList.filter((d) => (d.current_status || '').toLowerCase().includes('out'));
    return { statusParts, outside };
  }, [docList]);

  const pendingCount = counts.pending ?? pendingList.length;
  const dscTotal = dscInsight.counted;
  const docTotal = docList.length;
  // A tile, row or link only goes where this user is allowed to go.
  const to = (path) => (visibleModules.some((m) => m.path === path) ? path : undefined);

  // One short action list: the most overdue DSCs first, then clients to approve, then documents still out.
  const attention = [
    ...dscInsight.urgent.slice(0, 3).map((d, i) => {
      const overdue = d._days < 0;
      const color = overdue ? '#DC2626' : '#F59E0B';
      return {
        key: `dsc-${d.id || i}`, to: to('/dsc'), color, icon: FileText,
        title: d.holder_name || 'Unnamed holder',
        meta: ['DSC', d.client_name, fmtDate(d.expiry_date)].filter(Boolean).join(' · '),
        chip: overdue ? `${Math.abs(d._days)}d overdue` : `${d._days}d left`,
      };
    }),
    ...pendingList.slice(0, 1).map((c, i) => ({
      key: `cl-${c.id || i}`, to: to('/client-approvals'), color: '#EC4899', icon: UserPlus,
      title: c.company_name || 'Unnamed client',
      meta: ['Client approval', fmtDate(c.created_at)].filter(Boolean).join(' · '),
      chip: 'Pending',
    })),
    ...docInsight.outside.slice(0, 1).map((d, i) => ({
      key: `doc-${d.id || i}`, to: to('/documents'), color: '#0EA5E9', icon: Archive,
      title: d.document_type || 'Document',
      meta: ['Document', d.holder_name, d.current_location].filter(Boolean).join(' · '),
      chip: d.current_status || 'Out of Office',
    })),
  ];
  const attentionTotal = dscInsight.urgent.length + pendingCount + docInsight.outside.length;

  const moduleItems = visibleModules.map((m) => ({
    icon: m.icon, label: m.label, color: m.color, to: m.path, title: m.description, value: fmt(counts[m.countKey]),
  }));

  return (
    <div className="dk-root pb-6">
      <HubBanner
        icon={Archive}
        title="ClientSync"
        subtitle="Everything you keep on file — clients, DSCs, documents and credentials — with the items that need attention first."
        isDark={isDark}
      />

      <div className="dk-kpis mb-4">
        <KpiTile icon={AlertTriangle} label="DSC Expired" value={dscInsight.expired.length} hint="Past their expiry date" loading={loading} color="#EF4444" to={to('/dsc')} accent calmWhenZero />
        <KpiTile icon={Clock} label="DSC Expiring ≤30d" value={dscInsight.expiring30.length} hint="Renew this month" loading={loading} color="#F59E0B" to={to('/dsc')} accent calmWhenZero />
        <KpiTile icon={MapPin} label="Documents Out of Office" value={docInsight.outside.length} hint="Not back in the office" loading={loading} color="#0EA5E9" to={to('/documents')} accent calmWhenZero />
        <KpiTile icon={UserPlus} label="Clients Awaiting Approval" value={pendingCount} hint="Waiting for admin sign-off" loading={loading} color="#EC4899" to={to('/client-approvals')} accent calmWhenZero />
      </div>

      <div className="dk-board mb-4">
        <div className="dk-c6 flex">
          <DashPanel title="DSC health" subtitle="Certificate validity spread" icon={ShieldCheck} color={HUB_COLORS.emeraldGreen} pad>
            {loading ? <SkeletonRows /> : dscTotal === 0 ? (
              <EmptyState icon={ShieldCheck} text="No certificates on file yet." />
            ) : (
              <DonutChart
                total={dscTotal} centerLabel="certificates"
                ariaLabel={`DSC health: ${dscInsight.expired.length} expired, ${dscInsight.expiring30.length} expiring within 30 days, ${dscInsight.expiring90.length} in 31 to 90 days, ${dscInsight.healthy} valid beyond 90 days`}
                parts={[
                  { label: 'Expired', value: dscInsight.expired.length, color: '#DC2626' },
                  { label: 'Expiring within 30 days', value: dscInsight.expiring30.length, color: '#F59E0B' },
                  { label: 'Expiring in 31–90 days', value: dscInsight.expiring90.length, color: '#0EA5E9' },
                  { label: 'Valid beyond 90 days', value: dscInsight.healthy, color: '#16A34A' },
                ]}
              />
            )}
          </DashPanel>
        </div>

        <div className="dk-c6 flex">
          <DashPanel title="Document status mix" subtitle="Where every registered document stands" icon={PieChart} color="#F59E0B" pad>
            {loading ? <SkeletonRows /> : docTotal === 0 ? (
              <EmptyState icon={Archive} text="No documents recorded yet." />
            ) : (
              <DonutChart
                total={docTotal} centerLabel="documents"
                ariaLabel={`Documents by status: ${docInsight.statusParts.map((p) => `${p.value} ${p.label}`).join(', ')}`}
                parts={docInsight.statusParts}
              />
            )}
          </DashPanel>
        </div>

        <div className="dk-c12 flex">
          <DashPanel
            title="Needs attention" subtitle="DSCs, clients and documents to act on first" icon={AlertTriangle} color="#EF4444"
            footer={!loading && attention.length > 0 ? <PanelFoot left={`Showing ${attention.length} of ${attentionTotal}`} /> : null}
          >
            {loading ? <SkeletonRows /> : attention.length === 0 ? (
              <EmptyState icon={CheckCircle2} text="Nothing needs attention right now." tone="#16A34A" />
            ) : (
              attention.map((a) => (
                <DashRow
                  key={a.key} to={a.to}
                  lead={<LeadIcon icon={a.icon} color={a.color} />}
                  title={a.title} meta={a.meta}
                  chip={a.chip} chipColor={a.color}
                />
              ))
            )}
          </DashPanel>
        </div>
      </div>

      <DashSection label="Record Modules">
        {moduleItems.length === 0 ? (
          <p className="text-sm text-slate-500 dark:text-slate-400">You don't have access to any record modules yet. Contact your admin to request access.</p>
        ) : (
          <StatStrip items={moduleItems} />
        )}
      </DashSection>
    </div>
  );
}
