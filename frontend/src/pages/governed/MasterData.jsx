// Admin → Master Data: canonical company, client and user administration hub.
// The three masters sit on tabs (like General Settings): one section at a time.
import React, { useEffect, useState } from 'react';
import { useLocation, useSearchParams } from 'react-router-dom';
import { Building, Building2, Users2 } from 'lucide-react';
import { CompanyProfilesList } from '@/components/CompanyProfiles';
import CompanyUserManager from '@/components/CompanyUserManager';
import MasterDataClientManager from '@/components/MasterDataClientManager';
import { PageShell, PageBanner } from '@/components/ui/PageKit';
import { Tabs, TabsList, TabsTrigger } from '@/components/ui/tabs';
import '../../master-data-commercial.css';

const TABS = [
  { value: 'companies', label: 'Company Profiles', icon: Building },
  { value: 'clients', label: 'Client Details & Access', icon: Building2 },
  { value: 'users', label: 'User Details & Access', icon: Users2 },
];
const TAB_VALUES = TABS.map((t) => t.value);

function initialTab(searchParams, hash) {
  const fromQuery = searchParams.get('tab');
  if (TAB_VALUES.includes(fromQuery)) return fromQuery;
  const fromHash = String(hash || '').replace('#', '');
  return TAB_VALUES.includes(fromHash) ? fromHash : 'companies';
}

export default function MasterData() {
  const [searchParams, setSearchParams] = useSearchParams();
  const location = useLocation();
  const [tab, setTab] = useState(() => initialTab(searchParams, location.hash));
  // Mount a section the first time it is opened, then keep it (and its filters,
  // page and unsaved form state) alive while switching tabs.
  const [visited, setVisited] = useState(() => new Set([tab]));

  useEffect(() => {
    const next = initialTab(searchParams, location.hash);
    if (next !== tab && (searchParams.get('tab') || location.hash)) setTab(next);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [searchParams, location.hash]);

  useEffect(() => {
    setVisited((prev) => (prev.has(tab) ? prev : new Set(prev).add(tab)));
  }, [tab]);

  const changeTab = (value) => {
    setTab(value);
    const params = new URLSearchParams(searchParams);
    if (value === 'companies') params.delete('tab'); else params.set('tab', value);
    setSearchParams(params, { replace: true });
  };

  return (
    <PageShell className="master-data-page-shell">
      <PageBanner
        eyebrow="Admin"
        title="Master Data"
        subtitle="Manage company profiles, clients and staff users from one controlled master-data workspace."
      />

      <Tabs value={tab} onValueChange={changeTab}>
        <TabsList className="master-data-tabs">
          {TABS.map(({ value, label, icon: Icon }) => (
            <TabsTrigger key={value} value={value} id={`master-data-tab-${value}`} className="gap-1.5">
              <Icon className="h-3.5 w-3.5 shrink-0" />{label}
            </TabsTrigger>
          ))}
        </TabsList>
      </Tabs>

      {visited.has('companies') && (
        <div className="master-data-company-section" hidden={tab !== 'companies'} role="tabpanel" aria-labelledby="master-data-tab-companies">
          <CompanyProfilesList />
        </div>
      )}

      {visited.has('clients') && (
        <div hidden={tab !== 'clients'} role="tabpanel" aria-labelledby="master-data-tab-clients">
          <MasterDataSectionShell className="master-data-client-card">
            <MasterDataClientManager />
          </MasterDataSectionShell>
        </div>
      )}

      {visited.has('users') && (
        <div id="users" hidden={tab !== 'users'} role="tabpanel" aria-labelledby="master-data-tab-users">
          <MasterDataSectionShell className="master-data-user-card">
            <CompanyUserManager />
          </MasterDataSectionShell>
        </div>
      )}
    </PageShell>
  );
}

function MasterDataSectionShell({ className = '', children }) {
  return <div className={`master-data-section-shell ${className}`}>{children}</div>;
}
