// The second reading by AI: one switch for the office. Nothing shows unless the server allows it.
import React, { useEffect, useState } from 'react';
import { toast } from 'sonner';
import api from '@/lib/api';
import { styles } from './ui';

export default function AiReading({ disabled, isDark }) {
  const s = styles(isDark);
  const [state, setState] = useState(null);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    let live = true;
    api.get('/roc-sphere/reader/ai', { _silent: true, cache: false })
      .then(({ data }) => { if (live) setState(data); })
      .catch(() => {});                                  // reading works without it
    return () => { live = false; };
  }, []);

  if (!state?.available) return null;
  const change = async (on) => {
    setSaving(true);
    try {
      const { data } = await api.put('/roc-sphere/reader/ai', { on }, { _silent: true });
      setState(data);
    } catch (e) {
      toast.error(e?.response?.data?.detail || 'The AI reading could not be changed.');
    }
    setSaving(false);
  };
  return (
    <label className={`flex items-start gap-2 border px-2.5 py-2 text-[12px] ${s.line} ${s.text} ${state.can_change ? 'cursor-pointer' : ''}`}>
      <input type="checkbox" className="mt-0.5" checked={state.on} disabled={!state.can_change || disabled || saving} onChange={(e) => change(e.target.checked)} />
      <span>
        <b>Also read with AI (Google Gemini)</b>
        <span className={`block text-[11.5px] ${s.muted}`}>
          The audit report and financial statements are sent to Google to be read a second time. KYC cards and other files are not sent.
          {!state.can_change && ' Only an admin can switch this.'}
        </span>
      </span>
    </label>
  );
}
