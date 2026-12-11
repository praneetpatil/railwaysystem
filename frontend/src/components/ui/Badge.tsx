import type { HTMLAttributes } from 'react';
import { cn } from '@/lib/cn';

export type BadgeVariant = 'CNF' | 'RAC' | 'WL' | 'CAN' | 'TATKAL' | 'neutral' | 'info';

export interface BadgeProps extends HTMLAttributes<HTMLSpanElement> {
  variant?: BadgeVariant;
}

// The text always names the status, so colour is never the only signal.
const styles: Record<BadgeVariant, string> = {
  CNF: 'border-success/40 bg-success/10 text-success',
  RAC: 'border-warning/40 bg-warning/10 text-warning',
  WL: 'border-danger/40 bg-danger/10 text-danger',
  CAN: 'border-border bg-border/50 text-text-muted',
  TATKAL: 'border-accent bg-transparent text-warning',
  neutral: 'border-border bg-surface text-text',
  info: 'border-info/40 bg-info/10 text-info',
};

const defaultLabel: Partial<Record<BadgeVariant, string>> = {
  CNF: 'CNF',
  RAC: 'RAC',
  WL: 'WL',
  CAN: 'CAN',
  TATKAL: 'Tatkal',
};

export function Badge({ variant = 'neutral', className, children, ...rest }: BadgeProps) {
  return (
    <span
      className={cn(
        'inline-flex items-center rounded-full border px-2.5 py-0.5 font-mono text-caption font-medium',
        styles[variant],
        className,
      )}
      {...rest}
    >
      {children ?? defaultLabel[variant]}
    </span>
  );
}
