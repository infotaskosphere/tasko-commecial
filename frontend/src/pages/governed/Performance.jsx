// People Matrix → Performance: reviews and scores (backend/performance_reviews.py).
import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  Award, CheckCircle2, ClipboardCheck, Eye, FileText, Loader2, Pencil, Plus, Search, Send, Star, Trash2, TrendingUp, Users, X,
} from 'lucide-react';
import { toast } from 'sonner';
import api from '@/lib/api';
import useDark from '@/hooks/useDark';
import { currentDepartments, useDepartments } from '@/lib/departments';
import { PageShell, PageBanner, StatRow, EmptyState } from '@/components/ui/PageKit';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Textarea } from '@/components/ui/textarea';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';

const GRADIENT = 'linear-gradient(135deg, #0D3B66 0%, #1F6FB2 100%)';
const TYPE_LABELS = { monthly: 'Monthly', quarterly: 'Quarterly', half_yearly: 'Half-yearly', annual: 'Annual', probation: 'Probation', adhoc: 'Ad-hoc' };
const STATUS_STYLE = {
  draft: ['Draft', 'bg-slate-100 text-slate-600'],
  shared: ['Shared · awaiting acknowledgement', 'bg-amber-50 text-amber-700'],
  acknowledged: ['Acknowledged', 'bg-emerald-50 text-emerald-700'],
};
const scoreColor = (s) => (s == null ? '#94a3b8' : s >= 4.5 ? '#059669' : s >= 3.5 ? '#1F6FB2' : s >= 2.5 ? '#B45309' : '#DC2626');
const errText = (err, fallback) => (typeof err?.response?.data?.detail === 'string' ? err.response.data.detail : fallback);

function defaultPeriod() {
  const d = new Date();
  const q = Math.floor(d.getMonth() / 3) + 1;
  return `Q${q} ${d.getFullYear()}`;
}

function Stars({ value, onChange, size = 18 }) {
  return (
    <div className="flex items-center gap-0.5">
      {[1, 2, 3, 4, 5].map((n) => (
        <button key={n} type="button" disabled={!onChange} onClick={() => onChange?.(n)} aria-label={`${n} of 5`}
          className={onChange ? 'cursor-pointer hover:scale-110 transition' : 'cursor-default'}>
          <Star style={{ width: size, height: size }} className={n <= Math.round(value || 0) ? 'fill-amber-400 text-amber-400' : 'text-slate-300'} />
        </button>
      ))}
    </div>
  );
}

function ScorePill({ score, label }) {
  const c = scoreColor(score);
  return (
    <div className="flex items-center gap-2">
      <span className="inline-flex h-9 min-w-[3rem] items-center justify-center rounded-lg px-2 text-sm font-black" style={{ background: `${c}14`, color: c }}>
        {score == null ? '—' : String(Number(Number(score).toFixed(2)))}
      </span>
      <span className="text-xs font-semibold" style={{ color: c }}>{label}</span>
    </div>
  );
}

const EMPTY_FORM = (criteria) => ({
  employee_id: '', period: defaultPeriod(), review_type: 'quarterly', review_date: new Date().toISOString().slice(0, 10),
  ratings: criteria.map((c) => ({ criterion: c, score: 3, comment: '' })), strengths: '', improvements: '', goals: '',
});

export default function Performance() {
  const isDark = useDark();
  useDepartments();
  const [loading, setLoading] = useState(true);
  const [reviews, setReviews] = useState([]);
  const [perms, setPerms] = useState({ can_create: false, can_edit: false, can_delete: false, user_id: null });
  const [criteria, setCriteria] = useState([]);
  const [employees, setEmployees] = useState([]);
  const [tab, setTab] = useState('team');
  const [search, setSearch] = useState('');
  const [status, setStatus] = useState('all');
  const [editing, setEditing] = useState(null); // review id or 'new'
  const [form, setForm] = useState(null);
  const [saving, setSaving] = useState(false);
  const [viewing, setViewing] = useState(null);
  const [ackComment, setAckComment] = useState('');
  const [newCriterion, setNewCriterion] = useState('');

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const [r, p, c] = await Promise.all([
        api.get('/performance/reviews'),
        api.get('/performance/me/permissions'),
        api.get('/performance/criteria'),
      ]);
      setReviews(r.data.reviews || []);
      setPerms(p.data || {});
      setCriteria(c.data.criteria || []);
      if (p.data?.can_create) {
        api.get('/performance/employees').then((e) => setEmployees(e.data.employees || [])).catch(() => setEmployees([]));
      }
    } catch (err) {
      toast.error(errText(err, 'Could not load performance reviews.'));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { load(); }, [load]);

  const mine = useMemo(() => reviews.filter((r) => r.employee_id === perms.user_id), [reviews, perms.user_id]);
  const team = useMemo(() => reviews.filter((r) => r.employee_id !== perms.user_id), [reviews, perms.user_id]);
  const list = useMemo(() => {
    const q = search.trim().toLowerCase();
    return (tab === 'mine' ? mine : team).filter((r) => (status === 'all' || r.status === status) && (!q || [r.employee_name, r.period, r.reviewer_name, r.employee_designation].filter(Boolean).some((v) => String(v).toLowerCase().includes(q))));
  }, [tab, mine, team, search, status]);

  const scored = team.filter((r) => r.overall_score != null);
  const avg = scored.length ? scored.reduce((s, r) => s + r.overall_score, 0) / scored.length : null;

  const openNew = () => { setForm(EMPTY_FORM(criteria)); setEditing('new'); };
  const openEdit = (r) => {
    setForm({ employee_id: r.employee_id, period: r.period, review_type: r.review_type, review_date: r.review_date,
      ratings: (r.ratings || []).map((x) => ({ ...x, comment: x.comment || '' })), strengths: r.strengths || '', improvements: r.improvements || '', goals: r.goals || '' });
    setEditing(r.id);
  };

  const formAvg = form?.ratings?.length ? form.ratings.reduce((s, r) => s + Number(r.score || 0), 0) / form.ratings.length : null;

  const save = async (share) => {
    if (!form.employee_id) { toast.error('Choose the employee to review.'); return; }
    if (!form.ratings.length) { toast.error('Add at least one criterion.'); return; }
    setSaving(true);
    const body = { ...form, ratings: form.ratings.map((r) => ({ criterion: r.criterion, score: Number(r.score), comment: r.comment || undefined })), status: share ? 'shared' : 'draft' };
    try {
      if (editing === 'new') await api.post('/performance/reviews', body);
      else { const { employee_id, ...patch } = body; await api.put(`/performance/reviews/${editing}`, patch); }
      toast.success(share ? 'Review shared with the employee.' : 'Draft saved.');
      setEditing(null); setForm(null);
      load();
    } catch (err) {
      toast.error(errText(err, 'Could not save the review.'));
    } finally {
      setSaving(false);
    }
  };

  const remove = async (r) => {
    if (!window.confirm(`Delete the ${r.period} review for ${r.employee_name}?`)) return;
    try { await api.delete(`/performance/reviews/${r.id}`); toast.success('Review deleted.'); load(); }
    catch (err) { toast.error(errText(err, 'Could not delete the review.')); }
  };

  const acknowledge = async () => {
    try {
      const { data } = await api.post(`/performance/reviews/${viewing.id}/acknowledge`, { comment: ackComment });
      toast.success('Thanks — review acknowledged.');
      setViewing(data); setAckComment('');
      load();
    } catch (err) { toast.error(errText(err, 'Could not acknowledge.')); }
  };

  const setRating = (i, patch) => setForm((f) => ({ ...f, ratings: f.ratings.map((r, j) => (j === i ? { ...r, ...patch } : r)) }));
  const card = isDark ? 'bg-slate-800/60 border-slate-700' : 'bg-white border-slate-200';
  const muted = isDark ? 'text-slate-400' : 'text-slate-500';
  const canEditReview = (r) => perms.can_edit && r.status !== 'acknowledged' && (perms.is_admin || r.reviewer_id === perms.user_id);
  const canDeleteReview = (r) => perms.can_delete && (perms.is_admin || r.reviewer_id === perms.user_id);
  const deptLabel = (r) => (r.employee_department ? currentDepartments().label(r.employee_department) : '');

  return (
    <PageShell>
      <PageBanner icon={Award} eyebrow="People Matrix" title="Performance"
        subtitle="Review staff against clear criteria, share the review, and let each employee acknowledge it." />

      <StatRow items={[
        { icon: FileText, label: 'Team reviews', value: team.length, color: '#1F6FB2', loading },
        { icon: TrendingUp, label: 'Average score (of 5)', value: avg == null ? '—' : avg.toFixed(2), color: '#059669', loading },
        { icon: Send, label: 'Awaiting acknowledgement', value: team.filter((r) => r.status === 'shared').length, color: '#B45309', loading },
        { icon: ClipboardCheck, label: 'My reviews', value: mine.length, color: '#7C3AED', loading },
      ]} />

      <div className={`rounded-2xl border ${card}`}>
        <div className={`flex flex-wrap items-center gap-2 border-b px-4 py-3 ${isDark ? 'border-slate-700' : 'border-slate-100'}`}>
          <div className={`onx-tabs inline-flex rounded-lg border p-0.5 ${isDark ? 'border-slate-700' : 'border-slate-200'}`}>
            {[['team', `Team reviews (${team.length})`, Users], ['mine', `My reviews (${mine.length})`, ClipboardCheck]].map(([key, label, Icon]) => (
              <button data-on={tab === key} key={key} type="button" onClick={() => setTab(key)}
                className={`inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 text-xs font-bold transition ${tab === key ? 'bg-[#0D3B66] text-white' : muted}`}>
                <Icon className="h-3.5 w-3.5" />{label}
              </button>
            ))}
          </div>
          <div className="relative min-w-[200px] flex-1">
            <Search className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
            <Input value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Search employee, period, reviewer…" className="h-9 pl-9" />
          </div>
          <select value={status} onChange={(e) => setStatus(e.target.value)} className={`h-9 rounded-md border px-2 text-xs ${isDark ? 'border-slate-700 bg-slate-900 text-slate-200' : 'border-slate-200 bg-white'}`}>
            <option value="all">All statuses</option><option value="draft">Draft</option><option value="shared">Shared</option><option value="acknowledged">Acknowledged</option>
          </select>
          {perms.can_create && <Button onClick={openNew} className="h-9" style={{ background: GRADIENT }}><Plus className="mr-1.5 h-4 w-4" />New review</Button>}
        </div>

        {loading ? (
          <div className="flex justify-center py-14"><Loader2 className={`h-5 w-5 animate-spin ${muted}`} /></div>
        ) : !list.length ? (
          <EmptyState icon={Award} title={tab === 'mine' ? 'No reviews shared with you yet' : 'No reviews yet'}
            hint={tab === 'mine' ? 'When your reviewer shares a review it appears here for you to acknowledge.' : perms.can_create ? 'Start with “New review” — pick an employee, rate each criterion and share it.' : 'Reviews you are allowed to see will appear here.'}
            action={tab !== 'mine' && perms.can_create ? <Button onClick={openNew} style={{ background: GRADIENT }}><Plus className="mr-1.5 h-4 w-4" />New review</Button> : null} />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead><tr className={`border-b text-left text-[11px] uppercase tracking-wider ${isDark ? 'border-slate-700 text-slate-400' : 'border-slate-100 bg-slate-50 text-slate-500'}`}>
                <th className="px-4 py-3">Employee</th><th className="px-4 py-3">Period</th><th className="px-4 py-3">Score</th><th className="px-4 py-3">Status</th><th className="px-4 py-3">Reviewer</th><th className="px-4 py-3 text-right">Actions</th>
              </tr></thead>
              <tbody>
                {list.map((r) => (
                  <tr key={r.id} className={`border-b ${isDark ? 'border-slate-800 hover:bg-slate-800/60' : 'border-slate-100 hover:bg-slate-50'}`}>
                    <td className="px-4 py-3"><div className="font-semibold">{r.employee_name}</div><div className={`text-[11px] ${muted}`}>{[r.employee_designation, deptLabel(r)].filter(Boolean).join(' · ') || '—'}</div></td>
                    <td className="px-4 py-3"><div className="font-medium">{r.period}</div><div className={`text-[11px] ${muted}`}>{TYPE_LABELS[r.review_type] || r.review_type} · {r.review_date}</div></td>
                    <td className="px-4 py-3"><ScorePill score={r.overall_score} label={r.rating_label} /></td>
                    <td className="px-4 py-3"><span className={`rounded-full px-2 py-1 text-[10px] font-bold ${STATUS_STYLE[r.status]?.[1]}`}>{STATUS_STYLE[r.status]?.[0] || r.status}</span></td>
                    <td className={`px-4 py-3 text-xs ${muted}`}>{r.reviewer_name}</td>
                    <td className="px-4 py-3"><div className="flex justify-end gap-1">
                      <Button size="icon" variant="ghost" className="h-8 w-8" title="Open" onClick={() => { setViewing(r); setAckComment(''); }}><Eye className="h-4 w-4" /></Button>
                      {canEditReview(r) && <Button size="icon" variant="ghost" className="h-8 w-8" title="Edit" onClick={() => openEdit(r)}><Pencil className="h-4 w-4" /></Button>}
                      {canDeleteReview(r) && <Button size="icon" variant="ghost" className="h-8 w-8 text-red-500" title="Delete" onClick={() => remove(r)}><Trash2 className="h-4 w-4" /></Button>}
                    </div></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* ── Create / edit ── */}
      <Dialog open={!!editing} onOpenChange={(v) => { if (!v && !saving) { setEditing(null); setForm(null); } }}>
        <DialogContent className={`max-w-3xl max-h-[92vh] flex flex-col overflow-hidden ${isDark ? 'bg-slate-900 border-slate-800' : 'bg-white'}`}>
          <DialogHeader className="flex-shrink-0 px-6 py-4 border-b" style={{ background: GRADIENT }}>
            <DialogTitle className="text-white font-bold flex items-center gap-2"><Award className="h-5 w-5" />{editing === 'new' ? 'New performance review' : 'Edit review'}</DialogTitle>
            <DialogDescription className="text-white/70 text-sm">Rate each criterion from 1 (poor) to 5 (outstanding). The overall score is their average.</DialogDescription>
          </DialogHeader>
          {form && (
            <div className="flex-1 space-y-5 overflow-y-auto px-6 py-5">
              <div className="grid gap-3 sm:grid-cols-2">
                <label className="space-y-1 sm:col-span-2"><span className={`text-[11px] font-bold uppercase tracking-wider ${muted}`}>Employee *</span>
                  <select disabled={editing !== 'new'} value={form.employee_id} onChange={(e) => setForm((f) => ({ ...f, employee_id: e.target.value }))}
                    className={`h-10 w-full rounded-md border px-3 text-sm ${isDark ? 'border-slate-700 bg-slate-800 text-slate-100' : 'border-slate-200 bg-white'}`}>
                    <option value="">Select employee…</option>
                    {(editing === 'new' ? employees : [{ id: form.employee_id, full_name: reviews.find((r) => r.id === editing)?.employee_name }]).map((e) => (
                      <option key={e.id} value={e.id}>{e.full_name || e.email}{e.designation ? ` — ${e.designation}` : ''}</option>
                    ))}
                  </select></label>
                <label className="space-y-1"><span className={`text-[11px] font-bold uppercase tracking-wider ${muted}`}>Period *</span>
                  <Input value={form.period} onChange={(e) => setForm((f) => ({ ...f, period: e.target.value }))} placeholder="e.g. Q4 2026, FY 2026-27" /></label>
                <div className="grid grid-cols-2 gap-3">
                  <label className="space-y-1"><span className={`text-[11px] font-bold uppercase tracking-wider ${muted}`}>Type</span>
                    <select value={form.review_type} onChange={(e) => setForm((f) => ({ ...f, review_type: e.target.value }))} className={`h-9 w-full rounded-md border px-2 text-sm ${isDark ? 'border-slate-700 bg-slate-800 text-slate-100' : 'border-slate-200 bg-white'}`}>
                      {Object.entries(TYPE_LABELS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
                    </select></label>
                  <label className="space-y-1"><span className={`text-[11px] font-bold uppercase tracking-wider ${muted}`}>Review date</span>
                    <Input type="date" value={form.review_date || ''} onChange={(e) => setForm((f) => ({ ...f, review_date: e.target.value }))} className="h-9" /></label>
                </div>
              </div>

              <div>
                <div className="mb-2 flex items-center justify-between">
                  <span className={`text-[11px] font-bold uppercase tracking-wider ${muted}`}>Criteria</span>
                  <ScorePill score={formAvg} label={formAvg == null ? '' : `overall`} />
                </div>
                <div className="space-y-2">
                  {form.ratings.map((r, i) => (
                    <div key={i} className={`rounded-xl border p-3 ${isDark ? 'border-slate-700' : 'border-slate-200'}`}>
                      <div className="flex flex-wrap items-center gap-3">
                        <Input value={r.criterion} onChange={(e) => setRating(i, { criterion: e.target.value })} className="h-8 min-w-[180px] flex-1 font-semibold" />
                        <Stars value={r.score} onChange={(n) => setRating(i, { score: n })} />
                        <span className="w-6 text-sm font-bold" style={{ color: scoreColor(r.score) }}>{r.score}</span>
                        <button type="button" title="Remove criterion" onClick={() => setForm((f) => ({ ...f, ratings: f.ratings.filter((_, j) => j !== i) }))} className="text-slate-400 hover:text-red-500"><X className="h-4 w-4" /></button>
                      </div>
                      <Input value={r.comment} onChange={(e) => setRating(i, { comment: e.target.value })} placeholder="Comment (optional)" className="mt-2 h-8 text-xs" />
                    </div>
                  ))}
                </div>
                <div className="mt-2 flex gap-2">
                  <Input value={newCriterion} onChange={(e) => setNewCriterion(e.target.value)} placeholder="Add a criterion, e.g. Audit accuracy" className="h-8 text-xs"
                    onKeyDown={(e) => { if (e.key === 'Enter' && newCriterion.trim()) { e.preventDefault(); setForm((f) => ({ ...f, ratings: [...f.ratings, { criterion: newCriterion.trim(), score: 3, comment: '' }] })); setNewCriterion(''); } }} />
                  <Button type="button" size="sm" variant="outline" disabled={!newCriterion.trim()} onClick={() => { setForm((f) => ({ ...f, ratings: [...f.ratings, { criterion: newCriterion.trim(), score: 3, comment: '' }] })); setNewCriterion(''); }}><Plus className="mr-1 h-3.5 w-3.5" />Add</Button>
                </div>
              </div>

              {[['strengths', 'Strengths'], ['improvements', 'Areas to improve'], ['goals', 'Goals for next period']].map(([key, label]) => (
                <label key={key} className="block space-y-1"><span className={`text-[11px] font-bold uppercase tracking-wider ${muted}`}>{label}</span>
                  <Textarea rows={2} value={form[key]} onChange={(e) => setForm((f) => ({ ...f, [key]: e.target.value }))} /></label>
              ))}
            </div>
          )}
          <DialogFooter className="flex-shrink-0 gap-2 px-6 py-4 border-t">
            <Button variant="outline" disabled={saving} onClick={() => { setEditing(null); setForm(null); }}>Cancel</Button>
            <Button variant="outline" disabled={saving} onClick={() => save(false)}>Save draft</Button>
            <Button disabled={saving} onClick={() => save(true)} style={{ background: GRADIENT }} className="text-white">
              {saving ? <Loader2 className="mr-1.5 h-4 w-4 animate-spin" /> : <Send className="mr-1.5 h-4 w-4" />}Share with employee
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* ── View / acknowledge ── */}
      <Dialog open={!!viewing} onOpenChange={(v) => { if (!v) setViewing(null); }}>
        <DialogContent className={`max-w-2xl max-h-[92vh] flex flex-col overflow-hidden ${isDark ? 'bg-slate-900 border-slate-800' : 'bg-white'}`}>
          {viewing && (<>
            <DialogHeader className="flex-shrink-0 px-6 py-4 border-b" style={{ background: GRADIENT }}>
              <DialogTitle className="text-white font-bold">{viewing.employee_name} · {viewing.period}</DialogTitle>
              <DialogDescription className="text-white/70 text-sm">{TYPE_LABELS[viewing.review_type] || viewing.review_type} review by {viewing.reviewer_name} on {viewing.review_date}</DialogDescription>
            </DialogHeader>
            <div className="flex-1 space-y-4 overflow-y-auto px-6 py-5">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <ScorePill score={viewing.overall_score} label={viewing.rating_label} />
                <span className={`rounded-full px-2 py-1 text-[10px] font-bold ${STATUS_STYLE[viewing.status]?.[1]}`}>{STATUS_STYLE[viewing.status]?.[0]}</span>
              </div>
              <div className="space-y-2">
                {(viewing.ratings || []).map((r, i) => (
                  <div key={i} className={`rounded-xl border p-3 ${isDark ? 'border-slate-700' : 'border-slate-200'}`}>
                    <div className="flex items-center justify-between gap-3"><span className="text-sm font-semibold">{r.criterion}</span><Stars value={r.score} size={15} /></div>
                    {r.comment && <p className={`mt-1 text-xs ${muted}`}>{r.comment}</p>}
                  </div>
                ))}
              </div>
              {[['strengths', 'Strengths'], ['improvements', 'Areas to improve'], ['goals', 'Goals for next period']].filter(([k]) => viewing[k]).map(([k, label]) => (
                <div key={k}><p className={`text-[11px] font-bold uppercase tracking-wider ${muted}`}>{label}</p><p className="mt-1 whitespace-pre-wrap text-sm">{viewing[k]}</p></div>
              ))}
              {viewing.employee_comment && (
                <div className="rounded-xl border border-emerald-200 bg-emerald-50 p-3 text-sm text-emerald-900"><p className="text-[11px] font-bold uppercase tracking-wider">Employee comment</p><p className="mt-1">{viewing.employee_comment}</p></div>
              )}
              {viewing.employee_id === perms.user_id && viewing.status === 'shared' && (
                <div className={`rounded-xl border p-3 ${isDark ? 'border-slate-700' : 'border-blue-200 bg-blue-50/60'}`}>
                  <p className="text-sm font-semibold">Acknowledge this review</p>
                  <Textarea rows={2} value={ackComment} onChange={(e) => setAckComment(e.target.value)} placeholder="Your comment (optional)" className="mt-2" />
                  <Button onClick={acknowledge} className="mt-2" style={{ background: GRADIENT }}><CheckCircle2 className="mr-1.5 h-4 w-4" />Acknowledge</Button>
                </div>
              )}
            </div>
          </>)}
        </DialogContent>
      </Dialog>
    </PageShell>
  );
}
