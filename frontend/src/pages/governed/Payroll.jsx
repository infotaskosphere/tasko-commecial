// Payroll.jsx — full payroll module: employee & salary master, monthly payroll
// processing with EPF/EPS/EDLI + ESI + PT + TDS computation, payslips, and a
// compliance centre that produces the EPFO ECR 2.0 file, ESIC monthly
// contribution file, challan workings and the PF/ESI statutory forms.
import React, { useCallback, useEffect, useState } from 'react';
import { Users, Calculator, ShieldCheck, BarChart3, Settings2 } from 'lucide-react';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs';
import { useGovernance } from '@/hooks/useGovernance';
import EmployeeMasterPayroll from '@/components/payroll/EmployeeMasterPayroll';
import PayrollRun from '@/components/payroll/PayrollRun';
import ComplianceCenter from '@/components/payroll/ComplianceCenter';
import PayrollReports from '@/components/payroll/PayrollReports';
import PayrollSettings from '@/components/payroll/PayrollSettings';
import { Loader2 } from 'lucide-react';
import { toast } from 'sonner';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { listEmployees, listRuns, getSettings, loadPayroll, moveOldPayroll, payrollError } from '@/lib/payroll/store';

const MODULE = 'people_matrix';
const PAGE = 'can_view_payroll';

export default function Payroll() {
  const { hasActionAccess } = useGovernance();
  const canEdit = hasActionAccess ? hasActionAccess(MODULE, PAGE, 'edit') : true;

  const [employees, setEmployees] = useState([]);
  const [employeesLoading, setEmployeesLoading] = useState(true);
  const [runs, setRuns] = useState([]);
  const [settings, setSettings] = useState(getSettings);
  const [ready, setReady] = useState('loading'); // loading | ready | error
  const now = new Date();
  const [month, setMonth] = useState(now.getMonth() === 0 ? 12 : now.getMonth());
  const [year, setYear] = useState(now.getMonth() === 0 ? now.getFullYear() - 1 : now.getFullYear());

  // `reload` brings everything from the server; without it only what was just saved here is shown again.
  const refresh = useCallback(async (reload = false) => {
    setEmployeesLoading(true);
    try {
      if (reload === true) await loadPayroll();
      setRuns(listRuns());
      setSettings(getSettings());
      setEmployees(await listEmployees());
    } finally {
      setEmployeesLoading(false);
    }
  }, []);

  const open = useCallback(async () => {
    setReady('loading');
    try {
      let moved = 0;
      if (canEdit) {
        try { moved = await moveOldPayroll(); } catch { /* stays in this browser; tried again next time */ }
      }
      await refresh(true);
      setReady('ready');
      if (moved) toast.success('Payroll details from this computer are now saved in OneNexa. Every computer of your office will show them.');
    } catch (e) {
      setReady('error');
      toast.error(payrollError(e, 'Payroll could not be opened. Check your internet and try again.'));
    }
  }, [canEdit, refresh]);

  useEffect(() => { open(); }, [open]);

  if (ready !== 'ready') {
    return (
      <div className="p-6 max-w-[1400px] mx-auto">
        <Card className="p-10 text-center text-muted-foreground">
          {ready === 'loading'
            ? <><Loader2 className="w-4 h-4 animate-spin inline mr-2" />Opening payroll…</>
            : <div className="space-y-3"><p>Payroll could not be opened. Nothing is lost.</p><Button onClick={open}>Try again</Button></div>}
        </Card>
      </div>
    );
  }

  return (
    <div className="p-6 max-w-[1400px] mx-auto space-y-6">
      {/* Title/subtitle come from the People Matrix page header above. */}
      <Tabs defaultValue="run">
        <TabsList className="flex-wrap h-auto">
          <TabsTrigger value="employees"><Users className="w-4 h-4 mr-2" />Employees</TabsTrigger>
          <TabsTrigger value="run"><Calculator className="w-4 h-4 mr-2" />Process payroll</TabsTrigger>
          <TabsTrigger value="compliance"><ShieldCheck className="w-4 h-4 mr-2" />PF &amp; ESI returns</TabsTrigger>
          <TabsTrigger value="reports"><BarChart3 className="w-4 h-4 mr-2" />Reports</TabsTrigger>
          <TabsTrigger value="settings"><Settings2 className="w-4 h-4 mr-2" />Settings</TabsTrigger>
        </TabsList>

        <TabsContent value="employees" className="mt-4">
          <EmployeeMasterPayroll employees={employees} loading={employeesLoading} onChange={refresh} canEdit={canEdit} />
        </TabsContent>

        <TabsContent value="run" className="mt-4">
          <PayrollRun
            employees={employees}
            employeesLoading={employeesLoading}
            settings={settings}
            month={month}
            year={year}
            setMonth={setMonth}
            setYear={setYear}
            onSaved={refresh}
            canEdit={canEdit}
          />
        </TabsContent>

        <TabsContent value="compliance" className="mt-4">
          <ComplianceCenter runs={runs} employees={employees} settings={settings} />
        </TabsContent>

        <TabsContent value="reports" className="mt-4">
          <PayrollReports runs={runs} employees={employees} settings={settings} />
        </TabsContent>

        <TabsContent value="settings" className="mt-4">
          <PayrollSettings settings={settings} onChange={refresh} canEdit={canEdit} />
        </TabsContent>
      </Tabs>
    </div>
  );
}
