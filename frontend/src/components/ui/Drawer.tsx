import { X } from 'lucide-react';
import type { ReactNode } from 'react';
import { cn } from '@/lib/cn';
import { Button } from './Button';
import { ModalShell } from './ModalShell';

export interface DrawerProps {
  open: boolean;
  onClose: () => void;
  title: string;
  children: ReactNode;
  /** Edge the panel slides from. Bottom suits mobile filters. */
  side?: 'left' | 'right' | 'bottom';
}

const layout = {
  left: { overlay: 'justify-start', panel: 'h-full w-80 max-w-[85vw]' },
  right: { overlay: 'justify-end', panel: 'h-full w-80 max-w-[85vw]' },
  bottom: { overlay: 'items-end', panel: 'max-h-[85vh] w-full overflow-y-auto rounded-t-lg' },
} as const;

/** Side or bottom sheet with the same focus handling as Dialog. */
export function Drawer({ open, onClose, title, children, side = 'right' }: DrawerProps) {
  return (
    <ModalShell
      open={open}
      onClose={onClose}
      title={title}
      overlayClassName={layout[side].overlay}
      panelClassName={cn('p-4 outline-none', layout[side].panel)}
    >
      <div className="mb-4 flex items-center justify-between">
        <h2 aria-hidden className="text-h2">
          {title}
        </h2>
        <Button variant="ghost" size="sm" aria-label="Close panel" onClick={onClose}>
          <X aria-hidden className="h-4 w-4" />
        </Button>
      </div>
      {children}
    </ModalShell>
  );
}
