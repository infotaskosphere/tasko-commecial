// Close: done with this applicant, back to a clean first step. The searches stay in History.
import React from 'react';
import { X } from 'lucide-react';

export default function CloseButton({ className, disabled, onClick }) {
  return (
    <button type="button" data-testid="study-close" className={className} style={{ borderColor: '#15803d', color: '#15803d' }}
      disabled={disabled} onClick={onClick} title="Close this work and start a new one. The searches stay in History.">
      <X className="w-3.5 h-3.5" />Close
    </button>
  );
}
