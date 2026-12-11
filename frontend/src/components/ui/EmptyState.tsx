import type { LucideIcon } from 'lucide-react';
import { Inbox } from 'lucide-react';
import type { ReactNode } from 'react';

export interface EmptyStateProps {
  icon?: LucideIcon;
  title: string;
  /** One line of help. */
  description?: string;
  action?: ReactNode;
}

export function EmptyState({ icon: Icon = Inbox, title, description, action }: EmptyStateProps) {
  return (
    <div className="flex flex-col items-center gap-3 px-4 py-12 text-center">
      <span className="rounded-full bg-primary-soft p-3 text-primary">
        <Icon aria-hidden className="h-6 w-6" />
      </span>
      <h2 className="text-h2">{title}</h2>
      {description && <p className="max-w-md text-small text-text-muted">{description}</p>}
      {action}
    </div>
  );
}
