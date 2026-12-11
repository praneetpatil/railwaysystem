import type { LucideIcon } from 'lucide-react';
import { cn } from '@/lib/cn';
import { Card } from './Card';

export interface StatCardProps {
  label: string;
  value: string | number;
  /** Small line under the value, e.g. "last 15 min". */
  hint?: string;
  icon?: LucideIcon;
  tone?: 'default' | 'success' | 'warning' | 'danger';
}

const tones = {
  default: 'text-text',
  success: 'text-success',
  warning: 'text-warning',
  danger: 'text-danger',
} as const;

export function StatCard({ label, value, hint, icon: Icon, tone = 'default' }: StatCardProps) {
  return (
    <Card padding="sm" className="flex flex-col gap-1">
      <div className="flex items-center justify-between text-small text-text-muted">
        <span>{label}</span>
        {Icon && <Icon aria-hidden className="h-4 w-4" />}
      </div>
      <div className={cn('font-mono text-display tabular-nums', tones[tone])}>{value}</div>
      {hint && <div className="text-caption text-text-muted">{hint}</div>}
    </Card>
  );
}
