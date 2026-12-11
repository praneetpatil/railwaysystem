import { X } from 'lucide-react';
import type { ReactNode } from 'react';
import { Button } from './Button';
import { ModalShell } from './ModalShell';

export interface DialogProps {
  open: boolean;
  onClose: () => void;
  title: string;
  description?: string;
  children?: ReactNode;
  /** Buttons for the bottom row. */
  footer?: ReactNode;
  dismissible?: boolean;
}

/** Modal dialog: focus is trapped, Esc closes, focus returns to the opener. */
export function Dialog({
  open,
  onClose,
  title,
  description,
  children,
  footer,
  dismissible,
}: DialogProps) {
  return (
    <ModalShell
      open={open}
      onClose={onClose}
      title={title}
      description={description}
      {...(dismissible !== undefined ? { dismissible } : {})}
      overlayClassName="items-center justify-center p-4"
      panelClassName="w-full max-w-md rounded-lg p-6 outline-none"
    >
      <div className="flex items-start justify-between gap-4">
        <h2 aria-hidden className="text-h2">
          {title}
        </h2>
        <Button variant="ghost" size="sm" aria-label="Close dialog" onClick={onClose}>
          <X aria-hidden className="h-4 w-4" />
        </Button>
      </div>
      {description && <p className="mt-1 text-small text-text-muted">{description}</p>}
      {children && <div className="mt-4">{children}</div>}
      {footer && <div className="mt-6 flex flex-wrap justify-end gap-2">{footer}</div>}
    </ModalShell>
  );
}
