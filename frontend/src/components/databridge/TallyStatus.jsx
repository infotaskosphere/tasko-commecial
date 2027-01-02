// Databridge: is Tally open on this computer, and which company should be used?
import React, { useCallback, useEffect, useState } from 'react';
import { RefreshCw } from 'lucide-react';
import { AGENT_DOWNLOAD_URL } from '@/lib/desktopAgent';
import { getWhere, lookForTally, setWhere } from './tallyLink';
import { Btn, Chip, Spin, cx, inputCls } from './ui';

export function useTally(active) {
  const [info, setInfo] = useState({ state: 'looking', companies: [] });
  const [company, setCompany] = useState('');
  const look = useCallback(async () => {
    setInfo((i) => ({ ...i, state: 'looking' }));
    const r = await lookForTally();
    setInfo(r);
    setCompany((c) => (r.companies.some((x) => x.name === c) ? c : ''));
  }, []);
  useEffect(() => { if (active) look(); }, [active, look]);
  return { ...info, company, setCompany, look };
}

const SAY = {
  blocked: ['This browser does not let OneNexa reach programs on this computer.', 'Click the icon left of the address bar, allow "Local network access", then press Check again.'],
  noapp: ['The OneNexa software was not found on this computer.', 'Do this on the computer where Tally is open, with the OneNexa software running on it.'],
  old: ['The OneNexa software on this computer cannot reach Tally yet.', 'This comes with its next update. Until then, use a Tally file.'],
};

export default function TallyStatus({ tally, prefer = '' }) {
  const [where, setW] = useState(getWhere);
  const { state, companies, company, setCompany, look, message } = tally;
  // the company used last time, or the only one that is open
  useEffect(() => {
    if (company || !companies.length) return;
    const same = companies.find((c) => c.name.trim().toLowerCase() === prefer.trim().toLowerCase());
    if (same || companies.length === 1) setCompany((same || companies[0]).name);
  }, [companies, company, prefer, setCompany]);

  if (state === 'looking') return <div className="border border-slate-200 bg-slate-50 px-4 py-3"><Spin label="Looking for Tally on this computer…" /></div>;
  if (state === 'open' && companies.length) {
    return (
      <div className="flex flex-wrap items-end gap-3 border border-green-300 bg-green-50 px-4 py-3" data-testid="db-tally-open">
        <div className="min-w-[240px] flex-1">
          <p className="mb-1 text-[13px] font-bold text-green-800">✓ Tally is open on this computer</p>
          <select className={inputCls} aria-label="Company open in Tally" value={company} onChange={(e) => setCompany(e.target.value)}>
            <option value="">Choose the company…</option>
            {companies.map((c) => <option key={c.name}>{c.name}</option>)}
          </select>
        </div>
        <Btn icon={RefreshCw} onClick={look}>Check again</Btn>
        {company && prefer && company.trim().toLowerCase() !== prefer.trim().toLowerCase() && <p className="w-full text-xs font-semibold text-amber-800">⚠ Last time this client went into “{prefer}”. Check that “{company}” is the right company.</p>}
      </div>
    );
  }
  const [what, how] = SAY[state] || (state === 'open' ? ['Tally is open, but no company is open in it.', 'Open the company in Tally, then press Check again.'] : [message || 'Tally is not open on this computer.', '']);
  return (
    <div className="space-y-2 border border-amber-300 bg-amber-50 px-4 py-3 text-[13px] text-slate-800" data-testid={`db-tally-${state}`}>
      <div className="flex flex-wrap items-center justify-between gap-3"><p className="font-bold">{what}</p><Btn small icon={RefreshCw} onClick={look}>Check again</Btn></div>
      {how && <p>{how}{state === 'noapp' && <> <a href={AGENT_DOWNLOAD_URL} className="font-bold text-[#1F6FB2] hover:underline">Download the OneNexa software</a></>}</p>}
      {state === 'closed' && (
        <>
          <ol className="list-decimal space-y-0.5 pl-5">
            <li>Open Tally and the client's company.</li>
            <li>In TallyPrime press <b>F1</b> (Help) → <b>Settings</b> → <b>Connectivity</b> (in some versions <b>Advanced Configuration</b>) → <b>Client/Server configuration</b>.</li>
            <li>Set <b>TallyPrime acts as</b> to <b>Both</b> and <b>Port</b> to <b>9000</b>. Save, and let Tally restart.</li>
          </ol>
          <div className="flex flex-wrap items-end gap-2 pt-1">
            <label className="text-xs text-slate-600">Computer where Tally runs<input className={cx(inputCls, 'mt-0.5 !w-44')} aria-label="Tally computer" value={where.host} onChange={(e) => setW({ ...where, host: e.target.value })} /></label>
            <label className="text-xs text-slate-600">Port<input className={cx(inputCls, 'mt-0.5 !w-20')} inputMode="numeric" aria-label="Tally port" value={where.port} onChange={(e) => setW({ ...where, port: e.target.value })} /></label>
            <Btn onClick={() => { setWhere({ host: where.host.trim() || '127.0.0.1', port: Number(where.port) || 9000 }); look(); }}>Use this</Btn>
            <Chip tone="grey">127.0.0.1 = this computer</Chip>
          </div>
        </>
      )}
    </div>
  );
}
