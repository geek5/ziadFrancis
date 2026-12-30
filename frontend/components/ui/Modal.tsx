'use client';

import { useEffect } from 'react';

/** Minimal accessible modal: closes on Escape / backdrop click, traps nothing fancy. */
export default function Modal({
  title,
  subtitle,
  onClose,
  children,
  footer,
  width = 720,
}: {
  title: string;
  subtitle?: string;
  onClose: () => void;
  children: React.ReactNode;
  footer?: React.ReactNode;
  width?: number;
}) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose]);

  return (
    <div
      className="fixed inset-0 z-50 flex items-start justify-center overflow-y-auto bg-black/60 p-6"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-label={title}
        className="panel my-8 w-full shadow-2xl"
        style={{ maxWidth: width }}
      >
        <div className="flex items-start gap-3 border-b border-line px-4 py-3">
          <div className="min-w-0">
            <div className="truncate text-[13px] text-slate-100">{title}</div>
            {subtitle && <div className="mt-0.5 text-[11px] text-muted">{subtitle}</div>}
          </div>
          <button type="button" className="btn ml-auto" onClick={onClose} title="Close (Esc)">
            ✕
          </button>
        </div>
        <div className="max-h-[70vh] overflow-y-auto px-4 py-3">{children}</div>
        {footer && <div className="flex items-center gap-2 border-t border-line px-4 py-2">{footer}</div>}
      </div>
    </div>
  );
}
