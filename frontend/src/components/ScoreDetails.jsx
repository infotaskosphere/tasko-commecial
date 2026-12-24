/* "How you got these points": every part of the score with the records behind it. */
import React, { useEffect, useState } from 'react';
import { ChevronDown, ChevronRight, Loader2, Trophy } from 'lucide-react';
import { format, parseISO } from 'date-fns';
import api from '@/lib/api';
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog';

const day = (value) => { try { return value ? format(parseISO(value), 'dd MMM') : '—'; } catch { return value || '—'; } };
const dayName = (value) => { try { return format(parseISO(value), 'EEE, dd MMM'); } catch { return value; } };
const hours = (minutes) => (minutes ? `${Math.floor(minutes / 60)}h ${String(minutes % 60).padStart(2, '0')}m` : '—');
const GREEN = '#1F9D57', RED = '#DC2626', AMBER = '#D97706';

const STATUS = { present: ['Present', GREEN], late: ['Present', GREEN], wfh: ['Work from home', GREEN], half_day: ['Half day', AMBER], absent: ['Absent', RED], leave: ['Leave', AMBER] };

function Records({ part, evidence }) {
  const days = [...(evidence.days || [])].reverse();
  const present = days.filter((d) => ['present', 'late', 'wfh', 'half_day'].includes(d.status));
  let rows = [];
  if (part === 'attendance') {
    rows = days.map((d) => { const [text, color] = STATUS[d.status] || ['No record', AMBER]; return [dayName(d.date), text, color]; });
  } else if (part === 'punchin') {
    rows = present.map((d) => [dayName(d.date), d.late ? 'Late' : 'On time', d.late ? RED : GREEN]);
  } else if (part === 'hours') {
    rows = present.map((d) => [dayName(d.date), hours(d.minutes), null]);
  } else {
    const work = evidence.work || [];
    rows = (part === 'ontime' ? work.filter((w) => w.on_time !== null) : work).map((w) => [
      `${w.kind === 'todo' ? 'To-do: ' : ''}${w.title}`,
      part === 'ontime'
        ? `${w.on_time ? 'On time' : 'Late'} · due ${day(w.due_date)}, done ${day(w.completed_on)}`
        : (w.done ? `Done ${day(w.completed_on)}` : `Pending${w.due_date ? ` · due ${day(w.due_date)}` : ''}`),
      (part === 'ontime' ? w.on_time : w.done) ? GREEN : RED,
    ]);
  }
  if (!rows.length) return <p className="px-3 py-2 text-[11.5px] text-slate-400">Nothing recorded yet.</p>;
  return (
    <div className="max-h-56 overflow-y-auto divide-y divide-slate-100 dark:divide-slate-700">
      {rows.map(([name, value, color], i) => (
        <div key={i} className="flex items-center justify-between gap-3 px-3 py-1.5 text-[11.5px]">
          <span className="min-w-0 truncate text-slate-700 dark:text-slate-200" title={name}>{name}</span>
          <span className="flex-shrink-0 font-semibold tabular-nums" style={color ? { color } : undefined}>{value}</span>
        </div>
      ))}
    </div>
  );
}

export default function ScoreDetails({ userId, focus, onClose }) {
  const [card, setCard] = useState(null);
  const [failed, setFailed] = useState(false);
  const [openPart, setOpenPart] = useState(focus || null);

  useEffect(() => {
    let live = true;
    api.get(`/reports/score-card?period=monthly&user_id=${encodeURIComponent(userId)}`)
      .then((res) => { if (live) setCard(res.data); })
      .catch(() => { if (live) setFailed(true); });
    return () => { live = false; };
  }, [userId]);

  const evidence = card?.evidence;
  return (
    <Dialog open onOpenChange={(open) => { if (!open) onClose(); }}>
      <DialogContent className="max-w-xl">
        <DialogHeader icon={Trophy} eyebrow="Score card, this month">
          <DialogTitle>{card ? card.metric.user_name : 'Points'}</DialogTitle>
          <DialogDescription>
            {card
              ? `${card.metric.overall_score} out of 100 · ${card.rank ? `Rank #${card.rank} of ${card.total_ranked}` : 'Admins are not ranked'}`
              : 'How these points were earned'}
          </DialogDescription>
        </DialogHeader>
        {!card && !failed && <div className="flex justify-center py-8"><Loader2 className="h-5 w-5 animate-spin text-slate-400" /></div>}
        {failed && <p className="py-6 text-center text-sm text-red-600">Could not load the points. Please try again.</p>}
        {evidence && (
          <div className="space-y-2">
            {evidence.parts.map((part) => {
              const open = card.detailed && openPart === part.key;
              const Arrow = open ? ChevronDown : ChevronRight;
              return (
                <div key={part.key} className="border border-slate-200 dark:border-slate-700">
                  <button type="button" disabled={!card.detailed} onClick={() => setOpenPart(open ? null : part.key)}
                    aria-expanded={open} className="flex w-full items-center gap-3 px-3 py-2 text-left">
                    {card.detailed && <Arrow className="h-3.5 w-3.5 flex-shrink-0 text-slate-400" />}
                    <span className="min-w-0 flex-1">
                      <span className="block text-[12.5px] font-bold">{part.label}</span>
                      <span className="block text-[11px] text-slate-500 dark:text-slate-400">{part.how} = {part.percent}% of {part.weight}</span>
                    </span>
                    <span className="flex-shrink-0 text-[13px] font-black tabular-nums">{part.points.toFixed(1)}<span className="text-[11px] font-semibold text-slate-400">/{part.weight}</span></span>
                  </button>
                  {open && <div className="border-t border-slate-200 dark:border-slate-700"><Records part={part.key} evidence={evidence} /></div>}
                </div>
              );
            })}
            <div className="border border-slate-200 dark:border-slate-700 text-[12px]">
              <div className="flex justify-between px-3 py-1.5"><span>Points from the five parts</span><b className="tabular-nums">{evidence.earned.toFixed(1)}</b></div>
              <div className="flex justify-between px-3 py-1.5" style={evidence.penalty ? { color: RED } : undefined}>
                <span>Absence penalty, 2 per day up to 10{evidence.absent_days?.length ? ` (${evidence.absent_days.map(day).join(', ')})` : ''}</span>
                <b className="flex-shrink-0 pl-3 tabular-nums">−{evidence.penalty.toFixed(1)}</b>
              </div>
              {evidence.bonus > 0 && <div className="flex justify-between px-3 py-1.5" style={{ color: GREEN }}><span>Bonus for extra hours</span><b className="tabular-nums">+{evidence.bonus.toFixed(1)}</b></div>}
              <div className="flex justify-between border-t border-slate-200 dark:border-slate-700 px-3 py-2 text-[13px] font-black"><span>Total</span><span className="tabular-nums">{evidence.total.toFixed(1)}</span></div>
            </div>
            {!card.detailed && <p className="text-[11px] text-slate-500">The day and task records are shown only to this person and to admins.</p>}
          </div>
        )}
      </DialogContent>
    </Dialog>
  );
}
