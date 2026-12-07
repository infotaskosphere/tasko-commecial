import React from 'react';

/** Person pulling a door — "pull details from the GSTIN registry". */
export default function PullIcon({ className = 'h-4 w-4' }) {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" className={className} aria-hidden="true">
      <rect x="15" y="2.5" width="6.5" height="19" />
      <circle cx="16.8" cy="12" r="0.6" fill="currentColor" />
      <circle cx="6" cy="4.6" r="1.7" />
      <path d="M6.8 7.2 4.6 13.2" />
      <path d="M6.4 8.6 16.2 12" />
      <path d="M4.6 13.2 8.8 19.8" />
      <path d="M4.6 13.2 3.4 20.4" />
    </svg>
  );
}
