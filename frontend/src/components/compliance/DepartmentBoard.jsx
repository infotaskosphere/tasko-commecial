import React from 'react';
import { CheckCircle2, Edit2, Eye, Lock, Trash2, X } from 'lucide-react';
import { STATE, lanesOf, stateOf, whenText } from '@/lib/complianceBoard';

/**
 * The Compliance Tracker board: a blue box per department with its compliances under it, most urgent first.
 *   ownCategories   departments this person can change (null = all); the others are marked "View only"
 *   hits            {compliance id: [{client_name, status}]} while a company is being searched
 */
const STATUS = { not_started: 'Not Started', in_progress: 'In Progress', completed: 'Completed', filed: 'Filed', na: 'N/A' };

function Card({ item, isDark, canEdit, canDelete, hits, onOpen, onEdit, onDelete, onClose }) {
  const st = stateOf(item);
  const look = STATE[st.key];
  const closed = st.key === 'closed';
  const stats = item._stats || {};
  const act = (fn) => (e) => { e.stopPropagation(); fn(item); };
  const tool = 'flex h-6 items-center justify-center gap-1 border border-slate-200 bg-white px-1.5 text-[10px] font-bold text-slate-600 hover:border-blue-400 hover:text-blue-700 dark:border-slate-600 dark:bg-slate-800 dark:text-slate-300';
  return (
    <div role="button" tabIndex={0} onClick={() => onOpen(item)} onKeyDown={e => e.key === 'Enter' && e.target === e.currentTarget && onOpen(item)}
      data-testid="compliance-card" data-state={st.key} title={item.description || item.name}
      className="group relative min-h-[56px] min-w-0 cursor-pointer overflow-hidden border px-2.5 pb-2 pt-1.5 text-left transition-shadow hover:shadow-md focus-visible:outline focus-visible:outline-2 focus-visible:outline-blue-500"
      style={{
        borderColor: isDark ? '#334155' : '#e2e8f0', borderLeft: `4px solid ${look.color}`, borderStyle: closed ? 'dashed' : 'solid', borderLeftStyle: 'solid',
        backgroundColor: isDark ? (closed ? '#172033' : '#1e293b') : closed ? '#f8fafc' : '#fff',
      }}>
      <div className="flex items-center gap-1.5">
        <h3 className={`min-w-0 flex-1 truncate text-[12.5px] font-bold leading-5 ${closed ? 'text-slate-500 dark:text-slate-400' : 'text-slate-900 dark:text-slate-100'}`}>{item.name}</h3>
        <span className="flex-shrink-0 text-[11px] font-bold tabular-nums text-slate-700 dark:text-slate-200" title={`${stats.done || 0} of ${stats.total || 0} clients done`}>{stats.done || 0}/{stats.total || 0}</span>
      </div>
      <div className="flex items-center justify-between gap-1.5">
        <span className="min-w-0 truncate text-[11px] font-semibold text-slate-500 dark:text-slate-400">{item.fy_year ? `FY ${item.fy_year}` : item.period_label || 'No FY'}</span>
        <span className="inline-flex flex-shrink-0 items-center gap-1 px-1.5 text-[10.5px] font-bold leading-[18px]" style={{ backgroundColor: isDark ? `${look.color}26` : look.bg, color: isDark ? look.color : look.text }}>
          {closed && <Lock className="h-2.5 w-2.5" />}{whenText(st)}
        </span>
      </div>
      {hits?.slice(0, 2).map((h, i) => (
        <p key={i} className="mt-1 flex gap-1.5 truncate text-[11px] font-semibold text-blue-700 dark:text-blue-300"><span className="min-w-0 truncate">{h.client_name}</span><span className="flex-shrink-0 text-slate-500 dark:text-slate-400">{STATUS[h.status] || h.status}</span></p>
      ))}
      {hits?.length > 2 && <p className="mt-0.5 text-[10.5px] text-slate-500">+{hits.length - 2} more</p>}
      <span className="absolute inset-x-0 bottom-0 h-1 bg-slate-200 dark:bg-slate-700" aria-hidden="true"><span className="block h-full" style={{ width: `${stats.pct || 0}%`, backgroundColor: closed ? '#94a3b8' : '#1F6FB2' }} /></span>
      {canEdit && (
        <div className="absolute bottom-2 right-1.5 hidden gap-1 group-focus-within:flex group-hover:flex">
          <button type="button" className={tool} onClick={act(onClose)} title={closed ? 'Re-open this compliance' : 'Close it: it leaves the overdue counts and moves to Closed'}>
            {closed ? <><CheckCircle2 className="h-3 w-3" />Re-open</> : <><X className="h-3 w-3" />Close</>}
          </button>
          <button type="button" className={tool} onClick={act(onEdit)} aria-label={`Edit ${item.name}`} title="Edit"><Edit2 className="h-3 w-3" /></button>
          {canDelete && <button type="button" className={tool} onClick={act(onDelete)} aria-label={`Delete ${item.name}`} title="Delete"><Trash2 className="h-3 w-3 text-red-500" /></button>}
        </div>
      )}
    </div>
  );
}

export default function DepartmentBoard({ items, isDark, ownCategories = null, canManage, isAdmin, hits = {}, activeCategory, onCategory, ...on }) {
  const lanes = lanesOf(items);
  // Up to four departments beside each other; with one or two, their cards use the free width instead.
  const across = Math.min(4, lanes.length);
  const columns = { 1: '', 2: 'md:grid-cols-2', 3: 'md:grid-cols-2 xl:grid-cols-3', 4: 'md:grid-cols-2 xl:grid-cols-3 2xl:grid-cols-4' }[across];
  const cards = { 1: 'sm:grid-cols-2 xl:grid-cols-4', 2: 'xl:grid-cols-2' }[across] || '';
  return (
    <div className={`grid grid-cols-1 gap-3 ${columns}`} data-testid="department-board">
      {lanes.map((lane) => {
        const own = !ownCategories || ownCategories.includes(lane.key);
        const only = activeCategory === lane.key;
        return (
          <section key={lane.key} data-testid={`lane-${lane.key}`} className="flex min-w-0 flex-col border border-slate-200 bg-white shadow-sm dark:border-slate-700 dark:bg-slate-900">
            {/* every blue box has the same width, height and two lines */}
            <button type="button" onClick={() => onCategory(only ? 'all' : lane.key)} title={only ? 'Show all departments' : `Show only ${lane.label}`} aria-pressed={only}
              data-testid="lane-box" className="flex h-[56px] w-full flex-shrink-0 flex-col justify-center overflow-hidden px-3 text-left text-white" style={{ background: 'linear-gradient(135deg,#0D3B66,#1F6FB2)' }}>
              <span className="flex w-full items-center gap-2">
                <span className="min-w-0 flex-1 truncate text-sm font-bold leading-5">{lane.label}</span>
                {!own && <span className="inline-flex flex-shrink-0 items-center gap-1 bg-white/20 px-1.5 text-[10px] font-bold leading-4"><Eye className="h-3 w-3" />View only</span>}
                <span className="flex-shrink-0 text-sm font-bold leading-5 tabular-nums">{lane.pct}%</span>
              </span>
              <span className="flex w-full justify-between whitespace-nowrap text-[11px] leading-4 text-white/80">
                <span>{lane.items.length} compliance{lane.items.length === 1 ? '' : 's'}</span>
                <span className={lane.late ? 'font-bold text-white' : ''}>{lane.late ? `${lane.late} overdue` : 'None overdue'}</span>
              </span>
            </button>
            <div className={`grid grid-cols-1 content-start gap-2 p-2 ${cards}`}>
              {lane.items.map(item => (
                <Card key={item.id} item={item} isDark={isDark} canEdit={canManage && own} canDelete={isAdmin} hits={hits[item.id]} {...on} />
              ))}
            </div>
          </section>
        );
      })}
    </div>
  );
}
