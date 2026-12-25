import React, { memo, useEffect, useMemo, useState } from 'react';
import { format } from 'date-fns';
import api from '../../lib/api';

// One card, six panels on one line on a wide screen: Tasks, Leads and Attendance for the last 7 days
// (first series above the middle line, second below), then the three round task charts.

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

const BAR = 56; // tallest bar, px

function Panel({ isDark, title, children }) {
  return (
    <div className={`min-w-0 px-3 py-3 flex flex-col ${isDark ? 'bg-slate-800' : 'bg-white'}`}>
      <h4 className={`text-xs font-bold mb-2 ${isDark ? 'text-slate-100' : 'text-slate-800'}`}>{title}</h4>
      {children}
    </div>
  );
}

// Click a bar or its name to see only that one; click again to see both.
function TwinBars({ isDark, title, rows, up, down }) {
  const [only, setOnly] = useState(null);
  const toggle = (key) => setOnly((current) => (current === key ? null : key));
  const max = Math.max(1, ...rows.flatMap((r) => [r[up.key] || 0, r[down.key] || 0]));
  const muted = isDark ? 'text-slate-500' : 'text-slate-400';
  const bar = (row, series, isUp) => {
    const value = row[series.key] || 0;
    const hidden = only && only !== series.key;
    return (
      <div className={`flex flex-col items-center ${isUp ? 'justify-end' : 'justify-start'}`} style={{ height: BAR + 14 }}>
        {value > 0 && !hidden && (
          <>
            {isUp && <span className={`text-[10px] leading-[14px] ${muted}`}>{value}</span>}
            <button type="button" onClick={() => toggle(series.key)} aria-label={`${series.name} ${row.label}: ${value}`}
              title={`${series.name}: ${value}`} className="w-[70%] max-w-[26px] rounded-[3px] cursor-pointer"
              style={{ height: Math.max(3, (value / max) * BAR), background: series.color }} />
            {!isUp && <span className={`text-[10px] leading-[14px] ${muted}`}>{value}</span>}
          </>
        )}
      </div>
    );
  };
  return (
    <Panel isDark={isDark} title={title}>
      <div className="grid grid-cols-7 flex-1 items-center">
        {rows.map((row) => (
          <div key={row.date} className="min-w-0">
            {bar(row, up, true)}
            <div className={`text-center text-[10px] py-0.5 ${muted}`}>{row.label}</div>
            {bar(row, down, false)}
          </div>
        ))}
      </div>
      <div className="flex flex-wrap gap-x-3 gap-y-1 mt-2 text-[11px]">
        {[up, down].map((s) => (
          <button key={s.key} type="button" onClick={() => toggle(s.key)} aria-pressed={only === s.key}
            className={`flex items-center gap-1.5 ${only && only !== s.key ? 'opacity-40' : ''} ${isDark ? 'text-slate-400' : 'text-slate-500'}`}>
            <span className="w-2 h-2 rounded-sm" style={{ background: s.color }} />{s.legend}
          </button>
        ))}
      </div>
    </Panel>
  );
}

function Ring({ isDark, title, value, label, data, onSelect }) {
  const total = data.reduce((sum, d) => sum + (d.value || 0), 0);
  const R = 50;
  const LENGTH = 2 * Math.PI * R;
  let start = 0;
  return (
    <Panel isDark={isDark} title={title}>
      <svg viewBox="0 0 130 130" className="w-[124px] h-[124px] mx-auto" role="img" aria-label={`${title}: ${value} ${label}`}>
        <circle cx="65" cy="65" r={R} fill="none" stroke={isDark ? '#334155' : '#eef2f7'} strokeWidth="15" />
        {data.filter((d) => d.value > 0).map((d) => {
          const length = (LENGTH * d.value) / total;
          const offset = start;
          start += length;
          return (
            <circle key={d.name} cx="65" cy="65" r={R} fill="none" stroke={d.color} strokeWidth="15"
              strokeDasharray={`${Math.max(1, length - 1.5)} ${LENGTH}`} strokeDashoffset={-offset} transform="rotate(-90 65 65)"
              className="cursor-pointer" onClick={() => onSelect?.(d)}>
              <title>{`${d.name}: ${d.value}`}</title>
            </circle>
          );
        })}
        <text x="65" y="68" textAnchor="middle" fontSize="22" fontWeight="700" fill={isDark ? '#f1f5f9' : '#1e293b'}>{value}</text>
        <text x="65" y="83" textAnchor="middle" fontSize="9" fill="#94a3b8">{label}</text>
      </svg>
      <div className="mt-2 space-y-0.5">
        {data.map((d) => (
          <button key={d.name} type="button" onClick={() => onSelect?.(d)}
            className={`w-full flex items-center justify-between gap-2 text-[11px] rounded px-1 py-0.5 ${isDark ? 'text-slate-400 hover:bg-slate-700/60' : 'text-slate-500 hover:bg-slate-50'}`}>
            <span className="flex items-center gap-1.5 min-w-0"><span className="w-2 h-2 rounded-sm flex-shrink-0" style={{ background: d.color }} /><span className="truncate">{d.name}</span></span>
            <b className={`tabular-nums ${isDark ? 'text-slate-100' : 'text-slate-800'}`}>{d.value}</b>
          </button>
        ))}
      </div>
    </Panel>
  );
}

function SevenDaysTrend({ isDark, tasks = [], trendData, rings = [] }) {
  const [response, setResponse] = useState(null);

  useEffect(() => {
    let alive = true;
    api.get('/dashboard/activity-trend')
      .then((res) => { if (alive) setResponse(res.data || null); })
      .catch(() => {});
    return () => { alive = false; };
  }, []);

  const rows = useMemo(() => {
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
        date, label: format(day, 'EEE'), created, completed,
        leads_added: other?.leads_added || 0,
        leads_closed: other?.leads_closed || 0,
        present: other?.present || 0,
        late: other?.late || 0,
      };
    });
  }, [tasks, trendData, response]);

  const total = (key) => rows.reduce((sum, r) => sum + r[key], 0);
  const today = rows[rows.length - 1];
  // Without access to other people's records the server counts only your own, and the names say so.
  const myLeads = response?.own_leads_only;
  const myDays = response?.own_attendance_only;
  const series = (key, name, color, legend) => ({ key, name, color, legend });

  return (
    <div className={`rounded-xl shadow-sm border overflow-hidden min-w-0 ${isDark ? 'bg-slate-800 border-slate-700' : 'bg-white border-slate-200'}`}>
      <div className="px-4 pt-3 pb-1">
        <h3 className={`text-sm font-semibold ${isDark ? 'text-slate-100' : 'text-slate-800'}`}>7 Days Trend</h3>
        <p className={`text-[11px] ${isDark ? 'text-slate-500' : 'text-slate-400'}`}>Last 7 days for the first three; overall totals for the others</p>
      </div>
      <div className={`grid gap-px grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 min-[1600px]:grid-cols-6 ${isDark ? 'bg-slate-700' : 'bg-slate-100'}`}>
        <TwinBars isDark={isDark} title="Tasks" rows={rows}
          up={series('created', 'Tasks created', '#1F6FB2', `Created ${total('created')}`)}
          down={series('completed', 'Tasks completed', '#1FAF5A', `Completed ${total('completed')}`)} />
        <TwinBars isDark={isDark} title={myLeads ? 'My Leads' : 'Leads'} rows={rows}
          up={series('leads_added', 'Leads added', '#F59E0B', `Added ${total('leads_added')}`)}
          down={series('leads_closed', 'Leads closed', '#8B5CF6', `Closed ${total('leads_closed')}`)} />
        <TwinBars isDark={isDark} title={myDays ? 'My Attendance' : 'Attendance'} rows={rows}
          up={series('present', 'Present', '#0891B2', myDays ? `Present ${total('present')} days` : `Present ${today.present}`)}
          down={series('late', 'Came late', '#EF4444', myDays ? `Late ${total('late')} days` : `Late ${today.late}`)} />
        {rings.map((ring) => <Ring key={ring.title} isDark={isDark} {...ring} />)}
      </div>
    </div>
  );
}

export default memo(SevenDaysTrend);
