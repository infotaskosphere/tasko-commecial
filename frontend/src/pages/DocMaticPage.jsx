// DocMatic (CompliGenie): PDF and Office tools. The work is done on OneNexa's server (/api/docmatic), except
// Remove background, which runs in the browser. Copies of what is made are kept on the super admin's computer.
import React, { useState } from 'react';
import { useDark } from '@/hooks/useDark';
import { PageHeader, PageStatCards } from '@/components/layout/PageHeader';
import { NAVY, styles } from '@/components/roc/pvt/ui';
import { SHADES } from '@/components/roc/shades';
import { GROUPS, TOOLS } from '@/components/docmatic/tools';
import CutOut from '@/components/docmatic/CutOut';
import Saved from '@/components/docmatic/Saved';
import Workspace from '@/components/docmatic/Workspace';
import '@/components/roc/shade.css';

export default function DocMaticPage() {
  const isDark = useDark();
  const s = styles(isDark);
  const [group, setGroup] = useState('all');
  const [key, setKey] = useState('');
  const tool = TOOLS.find((x) => x.key === key);
  const shown = TOOLS.filter((x) => group === 'all' || x.group === group);
  const count = (...g) => TOOLS.filter((x) => g.includes(x.group)).length;

  return (
    <div style={SHADES.yearly} className={`roc-shade min-h-screen ${isDark ? 'bg-slate-950' : 'bg-slate-50'}`}>
      <div className="mb-6 space-y-4">
        <PageHeader
          eyebrow="Compliance"
          title={<img src="/docmatic-logo.png" alt="DocMatic" width="557" height="144" className="inline-block h-11 sm:h-14 w-auto align-middle" />}
          subtitle="PDF and Office tools, with your files kept on the super admin’s computer"
        />
        {!tool && <PageStatCards stats={[
          { label: 'Tools', value: TOOLS.length },
          { label: 'Organise & Optimise', value: count('organise', 'optimise') },
          { label: 'Convert', value: count('to', 'from') },
          { label: 'Edit & Security', value: count('edit', 'security') },
          { label: 'AI & pictures', value: count('ai', 'cutout') },
        ]} />}
      </div>

      <div role="tablist" aria-label="Kinds of tool" className="onx-tabs onx-tabs-compact mb-2">
        {[['all', 'All tools'], ...GROUPS, ['saved', 'Saved files']].map(([k, label]) => (
          <button key={k} type="button" role="tab" aria-selected={group === k} aria-current={group === k ? 'page' : undefined}
            onClick={() => { setGroup(k); setKey(''); }}><span>{label}</span></button>
        ))}
      </div>

      {tool ? <Workspace key={tool.key} tool={tool} onBack={() => setKey('')} isDark={isDark} />
        : group === 'saved' ? <Saved s={s} /> : group === 'cutout' ? <CutOut isDark={isDark} /> : (
          <div className="grid gap-2 grid-cols-2 sm:grid-cols-3 lg:grid-cols-4 xl:grid-cols-5 2xl:grid-cols-7 mb-8">
            {shown.map(({ key: k, icon: Icon, name, hint }) => (
              <button key={k} type="button" onClick={() => (k === 'cutout' ? setGroup('cutout') : setKey(k))} className={`flex items-center gap-2.5 p-2.5 text-left border hover:shadow-md transition-shadow ${s.card}`}>
                <span className="w-9 h-9 shrink-0 flex items-center justify-center text-white" style={{ background: NAVY }}><Icon className="w-4 h-4" /></span>
                <span className="min-w-0">
                  <span className={`block text-[12.5px] font-bold leading-tight ${s.text}`}>{name}</span>
                  <span className={`block text-[11px] leading-tight mt-0.5 ${s.muted}`}>{hint}</span>
                </span>
              </button>
            ))}
          </div>
        )}
    </div>
  );
}
