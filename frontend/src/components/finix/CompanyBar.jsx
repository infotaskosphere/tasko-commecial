// The company tab shown first on a Finix page: one company, or "All companies" where the page can combine them.
import React, { useEffect, useState } from 'react';
import { Building2 } from 'lucide-react';
import api from '@/lib/api';
import '@/tasks-action-bar.css';
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from '@/components/ui/dropdown-menu';

export function useCompanies() {
  const [companies, setCompanies] = useState([]);
  useEffect(() => {
    api.get('/companies/list').then((r) => {
      const list = Array.isArray(r.data) ? r.data : (r.data?.companies || []);
      setCompanies(list.map((c) => ({ id: c.id, name: c.name || c.company_name || c.id })));
    }).catch(() => setCompanies([]));
  }, []);
  return companies;
}

export default function CompanyBar({ companies, value, onChange, allowAll = true, children }) {
  const label = value ? (companies.find((c) => c.id === value)?.name || 'Company') : (allowAll ? 'All companies' : 'Select company');
  const extra = React.Children.toArray(children);
  return (
    <div className="ts-task-actionbar" data-task-action-bar="true" role="toolbar" aria-label="Company"
      style={{ gridAutoColumns: 'unset', gridTemplateColumns: `3fr ${'1fr '.repeat(extra.length)}`.trim() }}>
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <button type="button" data-tone="primary" title="Show one company or all companies">
            <Building2 className="h-4 w-4" /> {label}
          </button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="start" className="min-w-[220px]">
          {allowAll && <DropdownMenuItem onSelect={() => onChange('')}>All companies</DropdownMenuItem>}
          {companies.map((c) => <DropdownMenuItem key={c.id} onSelect={() => onChange(c.id)}>{c.name}</DropdownMenuItem>)}
        </DropdownMenuContent>
      </DropdownMenu>
      {children}
    </div>
  );
}
