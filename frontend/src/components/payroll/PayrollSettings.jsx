// PayrollSettings.jsx — establishment identifiers and statutory rate config.
import React, { useEffect, useState } from 'react';
import { Save, Download, Upload, Plus, Trash2, Loader2 } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Card } from '@/components/ui/card';
import { Switch } from '@/components/ui/switch';
import { toast } from 'sonner';
import { saveSettings, exportBackup, importBackup, payrollError } from '@/lib/payroll/store';
import { PT_STATES, ptForState, ptState } from '@/lib/payroll/professionalTax';

export default function PayrollSettings({ settings, onChange, canEdit = true }) {
  const [draft, setDraft] = useState(() => JSON.parse(JSON.stringify(settings)));
  const [busy, setBusy] = useState(false);
  useEffect(() => { setDraft(JSON.parse(JSON.stringify(settings))); }, [settings]);

  const set = (path, value) => {
    const next = JSON.parse(JSON.stringify(draft));
    const keys = path.split('.');
    let node = next;
    keys.slice(0, -1).forEach((k) => { node = node[k]; });
    node[keys[keys.length - 1]] = value;
    setDraft(next);
  };

  const save = async () => {
    setBusy(true);
    try { await saveSettings(draft); onChange(); toast.success('Payroll settings saved'); }
    catch (e) { toast.error(payrollError(e, 'Could not save. Check your internet and try again.')); }
    finally { setBusy(false); }
  };

  const backup = () => {
    const blob = new Blob([exportBackup()], { type: 'application/json' });
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = `payroll-backup-${new Date().toISOString().slice(0, 10)}.json`;
    a.click();
  };

  const restore = (file) => {
    if (!file) return;
    const reader = new FileReader();
    reader.onload = async () => {
      try { await importBackup(String(reader.result)); onChange(true); toast.success('Backup restored'); }
      catch (e) { toast.error(payrollError(e, 'That is not a payroll backup of this firm')); }
    };
    reader.readAsText(file);
  };

  return (
    <div className="space-y-4">
      <Card className="p-4 space-y-3">
        <div className="font-semibold text-sm">Establishment</div>
        <div className="grid sm:grid-cols-3 gap-3">
          <F label="Employer name" v={draft.employer.name} on={(v) => set('employer.name', v)} />
          <F label="Address" v={draft.employer.address} on={(v) => set('employer.address', v)} />
          <F label="PF establishment code" v={draft.employer.pfEstablishmentCode} on={(v) => set('employer.pfEstablishmentCode', v.toUpperCase())} />
          <F label="ESIC employer code (17 digits)" v={draft.employer.esicEmployerCode} on={(v) => set('employer.esicEmployerCode', v)} />
          <F label="TAN" v={draft.employer.tan} on={(v) => set('employer.tan', v.toUpperCase())} />
          <F label="PAN" v={draft.employer.pan} on={(v) => set('employer.pan', v.toUpperCase())} />
        </div>
      </Card>

      <div className="grid gap-4 lg:grid-cols-2">
        <Card className="p-4 space-y-3">
          <div className="flex items-center justify-between">
            <div className="font-semibold text-sm">Provident Fund</div>
            <Switch checked={draft.pf.enabled} onCheckedChange={(v) => set('pf.enabled', v)} />
          </div>
          <div className="grid sm:grid-cols-2 gap-3">
            <F label="Wage ceiling" type="number" v={draft.pf.wageCeiling} on={(v) => set('pf.wageCeiling', Number(v))} />
            <F label="Employee rate %" type="number" v={draft.pf.employeeRate} on={(v) => set('pf.employeeRate', Number(v))} />
            <F label="Employer rate %" type="number" v={draft.pf.employerRate} on={(v) => set('pf.employerRate', Number(v))} />
            <F label="EPS rate %" type="number" v={draft.pf.epsRate} on={(v) => set('pf.epsRate', Number(v))} />
            <F label="EDLI rate %" type="number" v={draft.pf.edliRate} on={(v) => set('pf.edliRate', Number(v))} />
            <F label="Admin rate %" type="number" v={draft.pf.adminRate} on={(v) => set('pf.adminRate', Number(v))} />
            <F label="Admin minimum ₹" type="number" v={draft.pf.adminMinimum} on={(v) => set('pf.adminMinimum', Number(v))} />
          </div>
          <div className="flex items-center justify-between rounded-md border px-3 py-2">
            <Label className="text-xs">Restrict contribution to the wage ceiling</Label>
            <Switch checked={draft.pf.restrictToCeiling} onCheckedChange={(v) => set('pf.restrictToCeiling', v)} />
          </div>
        </Card>

        <Card className="p-4 space-y-3">
          <div className="flex items-center justify-between">
            <div className="font-semibold text-sm">ESI</div>
            <Switch checked={draft.esi.enabled} onCheckedChange={(v) => set('esi.enabled', v)} />
          </div>
          <div className="grid sm:grid-cols-2 gap-3">
            <F label="Wage threshold" type="number" v={draft.esi.wageThreshold} on={(v) => set('esi.wageThreshold', Number(v))} />
            <F label="Disabled threshold" type="number" v={draft.esi.disabledThreshold} on={(v) => set('esi.disabledThreshold', Number(v))} />
            <F label="Employee rate %" type="number" v={draft.esi.employeeRate} on={(v) => set('esi.employeeRate', Number(v))} />
            <F label="Employer rate %" type="number" v={draft.esi.employerRate} on={(v) => set('esi.employerRate', Number(v))} />
          </div>
          <div className="text-xs text-muted-foreground">Contribution periods: April–September and October–March. Coverage continues to period end once an employee is covered.</div>
        </Card>

        <ProfessionalTaxCard pt={draft.pt} onChange={(pt) => setDraft({ ...draft, pt })} />

        <Card className="p-4 space-y-3">
          <div className="flex items-center justify-between">
            <div className="font-semibold text-sm">Labour Welfare Fund</div>
            <Switch checked={draft.lwf.enabled} onCheckedChange={(v) => set('lwf.enabled', v)} />
          </div>
          <div className="grid sm:grid-cols-2 gap-3">
            <F label="Employee ₹" type="number" v={draft.lwf.employee} on={(v) => set('lwf.employee', Number(v))} />
            <F label="Employer ₹" type="number" v={draft.lwf.employer} on={(v) => set('lwf.employer', Number(v))} />
          </div>
          <div className="flex items-center justify-between rounded-md border px-3 py-2">
            <Label className="text-xs">Show employer contribution on payslips</Label>
            <Switch checked={draft.payslip.showEmployerContribution} onCheckedChange={(v) => set('payslip.showEmployerContribution', v)} />
          </div>
        </Card>
        <Card className="p-4 space-y-3">
          <div className="flex items-center justify-between">
            <div className="font-semibold text-sm">Attendance → LOP</div>
            <Switch checked={draft.attendance.autoCalculateLop} onCheckedChange={(v) => set('attendance.autoCalculateLop', v)} />
          </div>
          <div className="text-xs text-muted-foreground">
            When on, loss-of-pay days on the Process payroll tab are pulled automatically from each
            employee's attendance for the selected month, instead of being typed in by hand. It's
            always still editable per employee before finalising.
          </div>
          <div className="flex items-center justify-between rounded-md border px-3 py-2">
            <Label className="text-xs">Treat approved leave as LOP too</Label>
            <Switch checked={draft.attendance.countLeaveAsLop} onCheckedChange={(v) => set('attendance.countLeaveAsLop', v)} />
          </div>
          <F label="Half-day / early-leave weight" type="number" v={draft.attendance.halfDayAsLop} on={(v) => set('attendance.halfDayAsLop', Number(v))} />
        </Card>
      </div>

      <Card className="p-4 flex flex-wrap gap-2">
        <Button disabled={!canEdit || busy} onClick={save}>{busy ? <Loader2 className="w-4 h-4 mr-2 animate-spin" /> : <Save className="w-4 h-4 mr-2" />}Save settings</Button>
        <Button variant="outline" onClick={backup}><Download className="w-4 h-4 mr-2" />Backup payroll data</Button>
        <label className="inline-flex">
          <input type="file" accept="application/json" hidden disabled={!canEdit} onChange={(e) => restore(e.target.files?.[0])} />
          <Button variant="outline" asChild><span><Upload className="w-4 h-4 mr-2" />Restore backup</span></Button>
        </label>
      </Card>
    </div>
  );
}

const BASIS = {
  month: { upto: 'Salary up to (a month)', amount: 'Tax a month' },
  year: { upto: 'Salary up to (a year)', amount: 'Tax a year' },
  half: { upto: 'Salary up to (6 months)', amount: 'Tax for 6 months' },
};

/** Professional tax: choose the state and its amounts are filled in; each can still be changed. */
function ProfessionalTaxCard({ pt, onChange }) {
  const state = ptState(pt.state);
  const basis = BASIS[pt.basis] || BASIS.month;
  const slabs = pt.slabs || [];
  const setSlab = (i, key, v) => onChange({ ...pt, slabs: slabs.map((s, j) => (j === i ? { ...s, [key]: v === '' ? null : Number(v) } : s)) });
  const monthly = (pt.basis || 'month') === 'month';
  const MONTH = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
  return (
    <Card className="p-4 space-y-3">
      <div className="flex items-center justify-between">
        <div className="font-semibold text-sm">Professional Tax</div>
        <Switch checked={pt.enabled} onCheckedChange={(v) => onChange({ ...pt, enabled: v })} />
      </div>
      <div className="space-y-1">
        <Label htmlFor="pt-state" className="text-xs text-muted-foreground">State where your office is</Label>
        <select id="pt-state" className="h-10 w-full rounded-md border bg-background px-3 text-sm" value={pt.state || ''}
          onChange={(e) => onChange(ptForState(e.target.value, pt))}>
          <option value="">Choose the state</option>
          {PT_STATES.map((s) => <option key={s.code} value={s.code}>{s.name}{s.none ? ' (no professional tax)' : ''}</option>)}
        </select>
      </div>
      {pt.auto && state && <div className="text-xs text-muted-foreground">Chosen from your company's details in Master Data. Save settings to keep it.</div>}
      {state?.none && <div className="text-xs text-muted-foreground">{state.name} does not take professional tax from salaries.</div>}
      {state && !state.none && (
        <>
          <div className="text-xs text-muted-foreground">
            {state.own || state.check
              ? `${state.own ? 'Rates for this state are not filled in, because they differ by area or person.' : 'Rates here can differ by area.'} Check with your local office and change them below.`
              : 'Rates for 2026-27 are filled in. Change them if your state changes them.'}
            {pt.basis === 'year' && ' A twelfth is taken each month, and the balance in March.'}
            {pt.basis === 'half' && ` Taken in ${(pt.halfMonths || []).map((x) => MONTH[x - 1]).join(' and ')}.`}
          </div>
          {slabs.map((s, i) => (
            <div key={i} className={`grid gap-2 items-end ${monthly ? 'grid-cols-[1fr_1fr_1fr_36px]' : 'grid-cols-[1fr_1fr_36px]'}`}>
              <F label={basis.upto} type="number" v={s.upto ?? ''} placeholder="And above" on={(v) => setSlab(i, 'upto', v)} />
              <F label={basis.amount} type="number" v={s.amount} on={(v) => setSlab(i, 'amount', v === '' ? 0 : v)} />
              {monthly && <F label="In February" type="number" v={s.februaryAmount ?? ''} placeholder="Same" on={(v) => setSlab(i, 'februaryAmount', v)} />}
              <Button size="icon" variant="ghost" title="Remove this row" aria-label="Remove this row" disabled={slabs.length < 2}
                onClick={() => onChange({ ...pt, slabs: slabs.filter((_, j) => j !== i) })}><Trash2 className="w-4 h-4" /></Button>
            </div>
          ))}
          <div className="flex flex-wrap items-end gap-3">
            <Button size="sm" variant="outline" onClick={() => onChange({ ...pt, slabs: [{ upto: 0, amount: 0 }, ...slabs] })}><Plus className="w-4 h-4 mr-2" />Add a row</Button>
            {Number(pt.women) > 0 && <div className="text-xs text-muted-foreground">Women earning up to ₹{Number(pt.women).toLocaleString('en-IN')} a month pay nothing.</div>}
          </div>
        </>
      )}
    </Card>
  );
}

function F({ label, v, on, type = 'text', placeholder }) {
  return (
    <div className="space-y-1">
      <Label className="text-xs text-muted-foreground">{label}</Label>
      <Input type={type} value={v ?? ''} placeholder={placeholder} aria-label={label} onChange={(e) => on(e.target.value)} />
    </div>
  );
}
