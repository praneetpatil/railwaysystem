import { Check } from 'lucide-react';
import { cn } from '@/lib/cn';

export interface StepperProps {
  steps: string[];
  /** Zero-based index of the current step. */
  current: number;
  className?: string;
}

/** Numbered progress steps. Done steps show a check, the current one has aria-current="step". */
export function Stepper({ steps, current, className }: StepperProps) {
  return (
    <nav aria-label="Progress" className={className}>
      <ol className="flex items-center gap-2">
        {steps.map((label, i) => {
          const done = i < current;
          const active = i === current;
          return (
            <li
              key={label}
              aria-current={active ? 'step' : undefined}
              className={cn('flex items-center gap-2', i > 0 && 'flex-1')}
            >
              {i > 0 && (
                <span
                  aria-hidden
                  className={cn('h-px flex-1', done || active ? 'bg-primary' : 'bg-border')}
                />
              )}
              <span
                className={cn(
                  'flex h-7 w-7 shrink-0 items-center justify-center rounded-full border text-caption font-medium',
                  done && 'border-primary bg-primary text-primary-fg',
                  active && 'border-primary text-primary',
                  !done && !active && 'border-border text-text-muted',
                )}
              >
                {done ? <Check aria-hidden className="h-4 w-4" /> : i + 1}
              </span>
              <span
                className={cn(
                  'text-small',
                  active ? 'font-semibold text-text' : 'sr-only text-text-muted sm:not-sr-only',
                )}
              >
                {label}
                {done && <span className="sr-only"> (done)</span>}
              </span>
            </li>
          );
        })}
      </ol>
    </nav>
  );
}
