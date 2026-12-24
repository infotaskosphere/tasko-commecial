import React, { memo, useEffect, useMemo, useState } from 'react';
import { format } from 'date-fns';
import { TrendingUp, TrendingDown } from 'lucide-react';
import { ResponsiveContainer, ComposedChart, Area, Line, XAxis, YAxis, CartesianGrid, Tooltip } from 'recharts';
import api from '../../lib/api';

const SERIES = [
  { key: 'created',      name: 'Tasks created',   color: '#1F6FB2' },
  { key: 'completed',    name: 'Tasks completed', color: '#1FAF5A' },
  { key: 'leads_added',  name: 'Leads added',     color: '#F59E0B' },
  { key: 'leads_closed', name: 'Leads closed',    color: '#8B5CF6' },
  { key: 'present',      name: 'Staff present',   color: '#0891B2' },
];

function lastSevenDays() {
  const days = [];
  for (let i = 6; i >= 0; i--) {
    const d = new Date();
    d.setHours(0, 0, 0, 0);
    d.setDate(d.getDate() - i);
    days.push(d);
  }
  return days;
}

// Tasks, leads and attendance for the last 7 days. Click a line (or its name below) to see only that
// line; click it again to see all of them.
function SevenDaysTrend({ isDark, tasks = [], trendData, onOpenTasks }) {
  const [response, setResponse] = useState(null);
  const [only, setOnly] = useState(null);

  useEffect(() => {
    let alive = true;
    api.get('/dashboard/activity-trend')
      .then((res) => { if (alive) setResponse(res.data || null); })
      .catch(() => {});
    return () => { alive = false; };
  }, []);

  const data = useMemo(() => {
    const taskByDate = Array.isArray(trendData) ? new Map(trendData.map((i) => [i.date, i])) : null;
    const activityByDate = new Map((response?.days || []).map((i) => [i.date, i]));
    return lastSevenDays().map((day) => {
      const date = format(day, 'yyyy-MM-dd');
      let created = 0, completed = 0;
      if (taskByDate) {
        created = Number(taskByDate.get(date)?.created || 0);
        completed = Number(taskByDate.get(date)?.completed || 0);
      } else {
        const next = new Date(day); next.setDate(next.getDate() + 1);
        const within = (value) => { const at = new Date(value); return at >= day && at < next; };
        for (const t of tasks) {
          if (t.created_at && within(t.created_at)) created++;
          if (t.status === 'completed' && t.updated_at && within(t.updated_at)) completed++;
        }
      }
      const other = activityByDate.get(date);
      return {
        label: format(day, 'EEE'), created, completed,
        leads_added: other?.leads_added ?? null,
        leads_closed: other?.leads_closed ?? null,
        present: other?.present ?? null,
      };
    });
  }, [tasks, trendData, response]);

  // A line the person may not see (or that has not loaded) has no numbers, so it is left out.
  // Without access to other people's records the server counts only your own, and the names say so.
  const ownName = {
    ...(response?.own_leads_only ? { leads_added: 'My leads added', leads_closed: 'My leads closed' } : {}),
    ...(response?.own_attendance_only ? { present: 'My attendance' } : {}),
  };
  const available = SERIES.filter((s) => data.some((d) => d[s.key] !== null))
    .map((s) => (ownName[s.key] ? { ...s, name: ownName[s.key] } : s));
  const focus = available.some((s) => s.key === only) ? only : null;
  const shown = focus ? available.filter((s) => s.key === focus) : available;
  const toggle = (key) => setOnly((current) => (current === key ? null : key));
  const total = (key) => data.reduce((sum, d) => sum + (d[key] || 0), 0);
  const legendText = (s) => {
    if (s.key !== 'present') return `${s.name} (${total(s.key)})`;
    return response?.own_attendance_only
      ? `${s.name} (${total('present')} days)`
      : `${s.name} (today ${data[data.length - 1].present || 0})`;
  };

  const totalCreated = total('created');
  const netTrend = totalCreated === 0 ? 0 : Math.round(((total('completed') - totalCreated) / totalCreated) * 100);
  const muted = isDark ? 'text-slate-500' : 'text-slate-400';
  const tick = { fontSize: 10, fill: isDark ? '#64748b' : '#94a3b8' };

  return (
    <div className={`rounded-xl shadow-sm border p-5 min-w-0 h-full flex flex-col ${isDark ? 'bg-slate-800 border-slate-700' : 'bg-white border-slate-200'}`}>
      <div className="flex items-start justify-between mb-1">
        <div>
          <h3 className={`text-sm font-semibold ${isDark ? 'text-slate-100' : 'text-slate-800'}`}>7 Days Trend</h3>
          <p className={`text-[11px] mt-0.5 ${muted}`}>
            {focus ? 'Click the line again to see all lines' : 'Click a line to see it on its own'}
          </p>
        </div>
        <div className="flex items-center gap-3">
          {onOpenTasks && (
            <button type="button" onClick={onOpenTasks} className={`text-[11px] font-medium hover:underline ${isDark ? 'text-blue-300' : 'text-blue-600'}`}>
              Open Tasks
            </button>
          )}
          <div title="Tasks completed compared with tasks created" className={`flex items-center gap-1 text-[11px] font-semibold px-2 py-1 rounded-full ${
            netTrend >= 0
              ? isDark ? 'bg-emerald-900/30 text-emerald-400' : 'bg-emerald-50 text-emerald-600'
              : isDark ? 'bg-red-900/30 text-red-400' : 'bg-red-50 text-red-600'
          }`}>
            {netTrend >= 0 ? <TrendingUp className="h-3 w-3" /> : <TrendingDown className="h-3 w-3" />}
            {Math.abs(netTrend)}%
          </div>
        </div>
      </div>
      <div className="flex-1 min-h-[180px] -ml-2 mt-2">
        <ResponsiveContainer width="100%" height="100%" minHeight={180}>
          <ComposedChart data={data} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
            <CartesianGrid vertical={false} stroke={isDark ? '#1e293b' : '#f1f5f9'} />
            <XAxis dataKey="label" tick={tick} axisLine={false} tickLine={false} />
            <YAxis tick={tick} axisLine={false} tickLine={false} width={22} allowDecimals={false} />
            <Tooltip contentStyle={{ background: isDark ? '#1e293b' : '#fff', border: `1px solid ${isDark ? '#334155' : '#e2e8f0'}`, borderRadius: 10, fontSize: 12 }} />
            {shown.map((s) => (
              <Area key={s.key} type="monotone" dataKey={s.key} name={s.name} stroke={s.color} strokeWidth={focus ? 2.5 : 2}
                fill={s.color} fillOpacity={focus ? 0.16 : 0.06} isAnimationActive={false}
                style={{ pointerEvents: 'none' }} activeDot={{ r: 4, style: { pointerEvents: 'none' } }} />
            ))}
            {/* wide invisible copy of each line, so a thin line is easy to click */}
            {shown.map((s) => (
              <Line key={`hit-${s.key}`} type="monotone" dataKey={s.key} stroke="transparent" strokeWidth={16}
                dot={false} activeDot={false} isAnimationActive={false} legendType="none" tooltipType="none"
                style={{ cursor: 'pointer' }} onClick={() => toggle(s.key)} />
            ))}
          </ComposedChart>
        </ResponsiveContainer>
      </div>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1 mt-2 text-[11px]">
        {available.map((s) => (
          <button key={s.key} type="button" onClick={() => toggle(s.key)} aria-pressed={focus === s.key}
            className={`flex items-center gap-1.5 transition-opacity ${focus && focus !== s.key ? 'opacity-40' : ''}`}>
            <span className="w-2 h-2 rounded-full" style={{ background: s.color }} />
            <span className={focus === s.key ? `font-semibold ${isDark ? 'text-slate-200' : 'text-slate-700'}` : isDark ? 'text-slate-400' : 'text-slate-500'}>{legendText(s)}</span>
          </button>
        ))}
      </div>
    </div>
  );
}

export default memo(SevenDaysTrend);
