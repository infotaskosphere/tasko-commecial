/* Where a Google / Microsoft connection started in the OneNexa computer software ends up in the browser
   (backend/desktop_oauth_return.py): it hands over to the software. No sign-in is needed here. */
import React, { useEffect } from 'react';

export default function DesktopReturn() {
  const raw = new URLSearchParams(window.location.search).get('next') || '/';
  const next = raw.startsWith('/') && !raw.startsWith('//') ? raw : '/';
  const result = new URLSearchParams(next.split('?')[1] || '');
  const failed = [...result.values()].some((v) => v === 'error' || v === 'cancelled');
  const link = `onenexa://return?next=${encodeURIComponent(next)}`;
  useEffect(() => { window.location.href = link; }, [link]);
  return (
    <div className="flex min-h-screen items-center justify-center bg-slate-50 p-6 text-center">
      <div className="max-w-md border border-slate-200 bg-white p-8">
        <h1 className="text-xl font-bold text-slate-900">{failed ? 'The account was not connected' : 'Account connected'}</h1>
        <p className="mt-2 text-sm text-slate-600">Go back to OneNexa on your computer. You can close this tab.</p>
        <a href={link} className="mt-5 inline-block bg-blue-700 px-5 py-2.5 text-sm font-semibold text-white">Open OneNexa</a>
      </div>
    </div>
  );
}
