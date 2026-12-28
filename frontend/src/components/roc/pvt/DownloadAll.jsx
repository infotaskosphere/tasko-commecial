// "Download Documents" and "Download Forms": each paper with a tick box; the ticked ones leave together in one ZIP, as
// Word, PDF or both, asked when Download is pressed.
import React, { useEffect, useState } from 'react';
import { createPortal } from 'react-dom';
import { FileArchive, FileText, Files, Loader2, X } from 'lucide-react';
import { NAVY, styles } from './ui';

export default function DownloadAll({ what = 'documents', groups, skipped, setSkipped, missing = [], loading, busy, onClose, onDownload, isDark, folders = 'one folder for each form', note }) {
  const s = styles(isDark);
  const [asking, setAsking] = useState(false);          // "Word, PDF or both?"
  useEffect(() => {
    const esc = (e) => { if (e.key === 'Escape') onClose(); };
    window.addEventListener('keydown', esc);
    return () => window.removeEventListener('keydown', esc);
  }, [onClose]);

  const all = groups.flatMap((g) => g.docs.map((d) => ({ ...d, folder: g.folder })));
  const chosen = all.filter((d) => !skipped.includes(d.key));
  const tick = (keys, on) => setSkipped(on ? skipped.filter((k) => !keys.includes(k)) : [...new Set([...skipped, ...keys])]);
  const box = (keys, label, extra) => {
    const on = keys.filter((k) => !skipped.includes(k)).length;
    return (
      <label className={`flex items-start gap-2 cursor-pointer ${extra}`}>
        <input type="checkbox" className="mt-0.5 shrink-0" checked={on === keys.length} ref={(el) => { if (el) el.indeterminate = on > 0 && on < keys.length; }}
          onChange={() => tick(keys, on !== keys.length)} />
        <span className="min-w-0 break-words">{label}</span>
      </label>
    );
  };

  return createPortal(
    <div className="fixed inset-0 z-[1000] flex items-center justify-center bg-black/50 p-3">
      <div role="dialog" aria-modal="true" aria-label={`Download ${what}`} className={`w-full max-w-[760px] max-h-[86vh] flex flex-col border ${s.card}`}>
        <div className="flex items-center justify-between px-3 py-2 text-white" style={{ background: NAVY }}>
          <span className="text-[13px] font-semibold">Download {what}: untick what you do not want</span>
          <button type="button" onClick={onClose} aria-label="Close"><X className="w-4 h-4" /></button>
        </div>
        <div className="flex-1 min-h-0 overflow-auto p-3 space-y-2">
          {loading && <p role="status" className={`flex items-center gap-2 text-[12px] ${s.muted}`}><Loader2 className="w-4 h-4 animate-spin" />Preparing the {what}…</p>}
          {!loading && missing.length > 0 && <p className="border border-amber-300 bg-amber-50 text-amber-900 px-2.5 py-1.5 text-[11.5px]">Still needed: {missing.join('; ')}.</p>}
          {note && <p className={`text-[11.5px] ${s.muted}`}>{note}</p>}
          <div className="grid gap-2 sm:grid-cols-2">
            {groups.map((g) => (
              <div key={g.label} className={`border ${s.line}`}>
                <div className={`px-2.5 py-1.5 border-b ${s.line} ${s.soft}`}>{box(g.docs.map((d) => d.key), g.label, `text-[12.5px] font-semibold ${s.text}`)}</div>
                <div className="px-2.5 py-1.5 space-y-1">
                  {g.docs.map((d) => <React.Fragment key={d.key}>{box([d.key], d.title.replace(/^\d+\.\s*/, ''), `text-[12px] ${s.text}`)}</React.Fragment>)}
                </div>
              </div>
            ))}
          </div>
        </div>
        {asking && chosen.length > 0 && (
          <div role="group" aria-label="Choose the file type" className={`flex flex-wrap items-stretch gap-2 p-2 border-t-2 ${s.soft}`} style={{ borderColor: NAVY }}>
            <span className={`self-center text-[12.5px] font-semibold mr-auto ${s.text}`}>Download {chosen.length} {chosen.length === 1 ? what.slice(0, -1) : what} as</span>
            {[['word', 'Word', 'can be edited', FileText], ['pdf', 'PDF', 'ready to sign', FileText], ['both', 'Both', 'Word and PDF', Files]].map(([kind, label, hint, Icon]) => (
              <button key={kind} type="button" disabled={!!busy} onClick={() => onDownload(chosen, kind)}
                className={`flex items-center gap-2 px-3 py-1.5 min-w-[132px] border text-left disabled:opacity-50 ${s.card} ${s.text}`} style={{ borderColor: NAVY }}>
                <Icon className="w-4 h-4 shrink-0" style={{ color: NAVY }} />
                <span><span className="block text-[12.5px] font-bold leading-tight">{label}</span><span className={`block text-[10.5px] leading-tight ${s.muted}`}>{hint}</span></span>
              </button>
            ))}
          </div>
        )}
        <div className={`flex flex-wrap items-center gap-2 p-2 border-t ${s.line}`}>
          <button type="button" className={s.btn} onClick={() => setSkipped([])}>Tick all</button>
          <button type="button" className={s.btn} onClick={() => setSkipped(all.map((d) => d.key))}>Untick all</button>
          <span className={`text-[11.5px] mr-auto ${s.muted}`}>{chosen.length} of {all.length} chosen · {folders}</span>
          <button type="button" className={s.btn} onClick={onClose}>Cancel</button>
          <button type="button" className={s.primary} style={{ background: NAVY }} disabled={loading || !!busy || !chosen.length} aria-expanded={asking} onClick={() => setAsking(true)}>
            <FileArchive className="w-3.5 h-3.5" />Download
          </button>
        </div>
      </div>
    </div>,
    document.body,
  );
}
