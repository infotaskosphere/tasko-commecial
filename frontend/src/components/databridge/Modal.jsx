// Databridge: the app's standard popup, with a footer row for the buttons.
import React from 'react';
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { cx } from './ui';

export default function Modal({ open, onClose, title, subtitle, wide, busy, children, footer, testId }) {
  return (
    <Dialog open={!!open} onOpenChange={(o) => { if (!o && !busy) onClose(); }}>
      <DialogContent className={cx('gap-0 rounded-none p-0', wide ? 'sm:max-w-4xl' : 'sm:max-w-xl')} data-testid={testId}>
        <DialogHeader className="px-5 py-4">
          <DialogTitle>{title}</DialogTitle>
          {subtitle ? <DialogDescription>{subtitle}</DialogDescription> : null}
        </DialogHeader>
        <div className="max-h-[68vh] min-w-0 overflow-y-auto px-5 py-4">{children}</div>
        {footer && <div className="flex flex-wrap items-center justify-end gap-2 border-t border-slate-200 bg-slate-50 px-5 py-3">{footer}</div>}
      </DialogContent>
    </Dialog>
  );
}
