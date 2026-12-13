// Trademark Sphere — Task board: Kanban per IP workflow (templates, custom columns, custom fields, SLA badges, drag to move).
import React, { useCallback, useEffect, useState } from 'react';
import { Check, Loader2, Pencil, Plus, Settings2, Trash2, X } from 'lucide-react';
import { toast } from 'sonner';
import api from '@/lib/api';
import useDark from '@/hooks/useDark';

const B = '/trademark-sphere/board';
const NAVY = '#0D3B66';
const SLA = { overdue: ['Overdue', '#dc2626'], approaching: ['Due soon', '#d97706'], on_track: ['On track', '#16a34a'], done: ['Done', '#64748b'] };
const FIELDS = [['application_number', 'Application no.'], ['class_number', 'Class'], ['jurisdiction', 'Jurisdiction'], ['attorney', 'Attorney'], ['fee', 'Fee (₹)']];
const err = (e, f) => e?.response?.data?.detail || f;

function Modal({ title, onClose, children, dark }) {
  return (
    <div className="fixed inset-0 z-50 bg-black/40 flex items-center justify-center p-4" role="dialog" aria-label={title}>
      <div className={`w-full max-w-lg max-h-[90vh] overflow-auto border ${dark ? 'bg-slate-900 border-slate-700 text-slate-100' : 'bg-white border-slate-300'}`}>
        <div className="flex items-center justify-between px-4 py-3 text-white font-bold text-sm" style={{ background: NAVY }}>{title}<button type="button" onClick={onClose} aria-label="Close"><X className="w-4 h-4" /></button></div>
        <div className="p-4">{children}</div>
      </div>
    </div>
  );
}

export default function BoardTab() {
  const dark = useDark();
  const [boards, setBoards] = useState([]);
  const [templates, setTemplates] = useState([]);
  const [boardId, setBoardId] = useState('');
  const [data, setData] = useState(null);
  const [modal, setModal] = useState(null);     // 'new-board' | 'columns' | {card}
  const [busy, setBusy] = useState(false);
  const [dragId, setDragId] = useState('');

  const input = `h-9 px-3 text-[13px] border outline-none w-full ${dark ? 'bg-slate-900 border-slate-700 text-slate-100' : 'bg-white border-slate-300'}`;
  const line = dark ? 'border-slate-700' : 'border-slate-200';
  const muted = dark ? 'text-slate-400' : 'text-slate-500';
  const primary = 'inline-flex items-center gap-1.5 h-9 px-3 text-[12px] font-semibold text-white disabled:opacity-50';
  const ghost = 'inline-flex items-center gap-1.5 h-9 px-3 text-[12px] font-semibold border border-slate-300 disabled:opacity-50';

  const loadBoards = useCallback(async (keep) => {
    try {
      const { data: d } = await api.get(`${B}/boards`); setBoards(d.boards);
      setBoardId((cur) => (keep && d.boards.some((b) => b.id === keep) ? keep : d.boards.some((b) => b.id === cur) ? cur : d.boards[0]?.id || ''));
    } catch (e) { toast.error(err(e, 'Could not load boards.')); }
  }, []);
  const loadCards = useCallback(async () => {
    if (!boardId) return;
    try { const { data: d } = await api.get(`${B}/boards/${boardId}/cards`); setData(d); } catch (e) { toast.error(err(e, 'Could not load cards.')); }
  }, [boardId]);
  useEffect(() => { loadBoards(); api.get(`${B}/templates`).then(({ data: d }) => setTemplates(d.templates)).catch(() => {}); }, [loadBoards]);
  useEffect(() => { loadCards(); }, [loadCards]);

  const move = async (cardId, column) => {
    const c = data.cards.find((x) => x.id === cardId);
    if (!c || c.column === column) return;
    setData((d) => ({ ...d, cards: d.cards.map((x) => (x.id === cardId ? { ...x, column } : x)) }));   // instant, then confirm
    try { await api.post(`${B}/cards/${cardId}/move`, { column }); loadCards(); loadBoards(boardId); } catch (e) { toast.error(err(e, 'Could not move.')); loadCards(); }
  };
  const run = async (fn, ok) => { setBusy(true); try { await fn(); if (ok) toast.success(ok); setModal(null); } catch (e) { toast.error(err(e, 'Something went wrong.')); } finally { setBusy(false); } };

  const NewBoard = () => {
    const [f, setF] = useState({ name: '', template: 'tm_filing' });
    return (
      <Modal title="New board" onClose={() => setModal(null)} dark={dark}>
        <div className="space-y-3 text-[12px] font-semibold">
          <label className="block">Name<input className={`${input} mt-1`} value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} data-testid="board-name" /></label>
          <label className="block">Workflow template
            <select className={`${input} mt-1`} value={f.template} onChange={(e) => setF({ ...f, template: e.target.value })}>{templates.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}</select>
          </label>
          <p className={`font-normal ${muted}`}>Columns: {(templates.find((t) => t.id === f.template)?.columns || []).join(' → ')}. You can change them afterwards.</p>
          <button type="button" className={primary} style={{ background: NAVY }} disabled={busy || !f.name.trim()} data-testid="board-create"
            onClick={() => run(async () => { const { data: d } = await api.post(`${B}/boards`, f); await loadBoards(d.id); setBoardId(d.id); }, 'Board created')}><Check className="w-4 h-4" />Create</button>
        </div>
      </Modal>
    );
  };
  const Columns = () => {
    const [name, setName] = useState(data.board.name);
    const [cols, setCols] = useState(data.board.columns.join('\n'));
    return (
      <Modal title="Board settings" onClose={() => setModal(null)} dark={dark}>
        <div className="space-y-3 text-[12px] font-semibold">
          <label className="block">Name<input className={`${input} mt-1`} value={name} onChange={(e) => setName(e.target.value)} /></label>
          <label className="block">Columns, one per line (the last one means done)<textarea className={`${input} mt-1 py-2 h-40`} value={cols} onChange={(e) => setCols(e.target.value)} data-testid="board-cols" /></label>
          <div className="flex justify-between">
            <button type="button" className={`${ghost} text-red-600`} onClick={() => run(async () => { await api.delete(`${B}/boards/${boardId}`); setData(null); await loadBoards(); }, 'Board deleted')}><Trash2 className="w-4 h-4" />Delete board</button>
            <button type="button" className={primary} style={{ background: NAVY }} disabled={busy} data-testid="board-save"
              onClick={() => run(async () => { await api.put(`${B}/boards/${boardId}`, { name, columns: cols.split('\n') }); await loadBoards(boardId); await loadCards(); }, 'Saved')}><Check className="w-4 h-4" />Save</button>
          </div>
        </div>
      </Modal>
    );
  };
  const CardForm = ({ card }) => {
    const [f, setF] = useState(card.id ? { title: card.title, assignee: card.assignee || '', due_date: card.due_date || '', note: card.note || '', fields: card.fields || {}, column: card.column } : { title: '', assignee: '', due_date: '', note: '', fields: {}, column: card.column });
    return (
      <Modal title={card.id ? 'Edit task' : 'Add task'} onClose={() => setModal(null)} dark={dark}>
        <div className="space-y-3 text-[12px] font-semibold">
          <label className="block">Task<input className={`${input} mt-1`} value={f.title} maxLength={160} onChange={(e) => setF({ ...f, title: e.target.value })} data-testid="card-title" /></label>
          <div className="grid grid-cols-2 gap-3">
            <label className="block">Assigned to<input className={`${input} mt-1`} value={f.assignee} onChange={(e) => setF({ ...f, assignee: e.target.value })} /></label>
            <label className="block">Due date<input type="date" className={`${input} mt-1`} value={f.due_date} onChange={(e) => setF({ ...f, due_date: e.target.value })} data-testid="card-due" /></label>
          </div>
          <div className="grid grid-cols-2 gap-3">{FIELDS.map(([k, l]) => <label key={k} className="block">{l}<input className={`${input} mt-1`} value={f.fields[k] || ''} onChange={(e) => setF({ ...f, fields: { ...f.fields, [k]: e.target.value } })} /></label>)}</div>
          <label className="block">Note<textarea className={`${input} mt-1 py-2 h-16`} value={f.note} onChange={(e) => setF({ ...f, note: e.target.value })} /></label>
          <button type="button" className={primary} style={{ background: NAVY }} disabled={busy || !f.title.trim()} data-testid="card-save"
            onClick={() => run(async () => { const body = { board_id: boardId, title: f.title, column: f.column, assignee: f.assignee, due_date: f.due_date || null, note: f.note, fields: f.fields, tm_id: card.tm_id || null };
              if (card.id) await api.put(`${B}/cards/${card.id}`, body); else await api.post(`${B}/cards`, body); await loadCards(); await loadBoards(boardId); }, 'Saved')}><Check className="w-4 h-4" />Save</button>
        </div>
      </Modal>
    );
  };

  if (!boards.length && !data) return <div className="py-16 text-center"><Loader2 className="w-6 h-6 animate-spin inline" /></div>;
  const cols = data?.board?.columns || [];
  return (
    <div className="space-y-3" data-testid="board-tab">
      <div className="flex flex-wrap items-center gap-2">
        <select className={`${input} !w-64`} value={boardId} onChange={(e) => { setData(null); setBoardId(e.target.value); }} aria-label="Board">
          {boards.map((b) => <option key={b.id} value={b.id}>{b.name} ({b.cards}{b.overdue ? ` · ${b.overdue} overdue` : ''})</option>)}
        </select>
        <button type="button" className={primary} style={{ background: NAVY }} onClick={() => setModal('new-board')} data-testid="new-board"><Plus className="w-4 h-4" />New board</button>
        {data && <button type="button" className={ghost} onClick={() => setModal('columns')}><Settings2 className="w-4 h-4" />Columns</button>}
      </div>
      {data ? (
        <div className="overflow-x-auto pb-2">
          <div className="grid gap-3 min-w-max" style={{ gridTemplateColumns: `repeat(${cols.length}, 270px)` }}>
            {cols.map((col, i) => {
              const list = data.cards.filter((c) => c.column === col);
              return (
                <div key={col} className={`border ${line} ${dark ? 'bg-slate-900' : 'bg-slate-50'}`} onDragOver={(e) => e.preventDefault()} onDrop={() => { if (dragId) move(dragId, col); setDragId(''); }} data-testid={`col-${i}`}>
                  <div className={`flex items-center justify-between px-3 h-10 border-b font-bold text-[12px] ${line}`} style={{ color: dark ? '#e2e8f0' : NAVY }}>
                    <span className="truncate">{col} <span className={muted}>({list.length})</span></span>
                    <button type="button" aria-label={`Add task to ${col}`} onClick={() => setModal({ card: { column: col } })}><Plus className="w-4 h-4" /></button>
                  </div>
                  <div className="p-2 space-y-2 min-h-[120px]">
                    {list.map((c) => {
                      const [label, color] = SLA[c.sla] || [];
                      return (
                        <div key={c.id} draggable onDragStart={() => setDragId(c.id)} className={`border p-2 text-[12px] cursor-grab ${dark ? 'bg-slate-800 border-slate-700' : 'bg-white border-slate-300'}`} data-testid={`card-${c.id}`}>
                          <div className="flex items-start justify-between gap-2">
                            <div className="font-bold break-words">{c.title}</div>
                            <span className="flex gap-1.5 shrink-0">
                              <button type="button" aria-label="Edit" onClick={() => setModal({ card: c })}><Pencil className="w-3.5 h-3.5" /></button>
                              <button type="button" aria-label="Delete" className="text-red-600" onClick={() => api.delete(`${B}/cards/${c.id}`).then(() => { loadCards(); loadBoards(boardId); }).catch((e) => toast.error(err(e, 'Could not delete.')))}><Trash2 className="w-3.5 h-3.5" /></button>
                            </span>
                          </div>
                          {(c.fields?.application_number || c.fields?.class_number) && <div className={muted}>{c.fields.application_number} {c.fields.class_number && `· Class ${c.fields.class_number}`}</div>}
                          <div className="flex flex-wrap items-center gap-1.5 mt-1.5">
                            {label && <span className="px-1.5 py-0.5 text-[10px] font-bold text-white" style={{ background: color }}>{label}{c.sla !== 'done' && c.days_left != null ? ` · ${c.days_left < 0 ? `${-c.days_left}d late` : `${c.days_left}d`}` : ''}</span>}
                            {c.assignee && <span className={muted}>{c.assignee}</span>}
                            {c.fields?.fee && <span className={muted}>₹{c.fields.fee}</span>}
                          </div>
                        </div>
                      );
                    })}
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      ) : <div className="py-12 text-center"><Loader2 className="w-5 h-5 animate-spin inline" /></div>}
      <p className={`text-[11px] ${muted}`}>Drag a task to another column to move it. A task past its due date turns red and the team is told once. The last column means done.</p>
      {modal === 'new-board' && <NewBoard />}
      {modal === 'columns' && data && <Columns />}
      {modal?.card && <CardForm card={modal.card} />}
    </div>
  );
}
