import React, { useCallback, useEffect, useState } from 'react';
import { toast } from 'sonner';
import { Check, Trash2 } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Box, MeetrixBanner, NAVY } from '@/components/meetrix/MeetrixCommon';
import { meetrixApi, meetrixError } from '@/lib/meetrixApi';

export default function MeetrixLearning() {
  const [v, setV] = useState({ items: [], terms: [] }); const [term, setTerm] = useState(''); const [heard, setHeard] = useState(''); const [sure, setSure] = useState(false);
  const load = useCallback(() => meetrixApi.vocab().then(setV).catch((e) => toast.error(meetrixError(e))), []);
  useEffect(() => { load(); }, [load]);
  const add = async () => { if (!term.trim()) return; try { setV(await meetrixApi.addVocab(term.trim(), heard.trim())); setTerm(''); setHeard(''); } catch (e) { toast.error(meetrixError(e)); } };
  const inp = 'border border-slate-300 dark:border-slate-600 dark:bg-slate-900 px-3 py-2 text-sm rounded-none';
  return (
    <div className="w-full min-w-0 space-y-4">
      <MeetrixBanner title="Learning & Vocabulary" subtitle="Names and terms Meetrix has learned. Private to you" />
      <Box title="Teach Meetrix a name or term">
        <div className="flex flex-wrap gap-2">
          <input value={term} onChange={(e) => setTerm(e.target.value)} placeholder="Correct spelling, e.g. Nainesh" className={`${inp} flex-1 min-w-[200px]`} />
          <input value={heard} onChange={(e) => setHeard(e.target.value)} placeholder="Often heard as (optional), e.g. Nainish" className={`${inp} flex-1 min-w-[200px]`} />
          <Button onClick={add} className="rounded-none text-white" style={{ background: NAVY }}><Check className="h-4 w-4 mr-1.5" />Add</Button>
        </div>
        <p className="text-[11px] text-slate-500 mt-2">Meetrix also learns by itself when you fix a transcript and save it.</p>
      </Box>
      <Box title={`Known names and terms (${v.terms.length})`} right={<button onClick={async () => { if (!sure) { setSure(true); return; } setV(await meetrixApi.resetVocab()); setSure(false); }} className={`text-xs ${sure ? 'text-red-600 font-semibold' : 'text-slate-500 hover:text-red-600'}`}>{sure ? 'Confirm: erase everything Meetrix learned?' : 'Reset learning'}</button>}>
        {v.items.length ? <div className="divide-y divide-slate-100 dark:divide-slate-700">{v.items.map((r) => (
          <div key={r.id} className="flex items-center justify-between py-2 text-sm"><span><b>{r.term}</b>{r.heard_as ? <span className="text-slate-500"> ← heard as “{r.heard_as}”</span> : null}</span>
            <span className="flex items-center gap-3 text-xs text-slate-500">{r.source === 'learned' ? 'learned' : 'added'} · used {r.count || 1}×<button onClick={async () => setV(await meetrixApi.delVocab(r.id))} className="hover:text-red-600"><Trash2 className="h-4 w-4" /></button></span></div>))}</div>
          : <p className="text-sm text-slate-500">Nothing yet.</p>}
      </Box>
    </div>
  );
}
