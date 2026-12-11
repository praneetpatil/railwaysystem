import { forwardRef, type ButtonHTMLAttributes } from 'react';
import { cn } from '@/lib/cn';
import { BERTH_NAMES, SEAT_STYLES, type SeatStatus } from './seatStyles';

export interface BerthProps extends Omit<
  ButtonHTMLAttributes<HTMLButtonElement>,
  'onClick' | 'type' | 'aria-label'
> {
  coachLabel: string;
  number: number;
  /** berth_t code: LB, MB, UB, SL, SU, WS ... */
  type: string;
  /** Status from the server; ``selected`` overrides the look for the current user's choice. */
  status: 'AVAILABLE' | 'HELD' | 'BOOKED' | 'BLOCKED';
  selected?: boolean;
  /** Let non-available berths be toggled too (admin tools: block / unblock). */
  selectable?: boolean;
  /** Quota tag in the corner: "LD" shows L, "SS" shows SS. */
  quota?: string;
  /** Plays the 300 ms pulse ring (a live status change). */
  pulse?: boolean;
  onToggle?: () => void;
}

/** One berth as a button. Only AVAILABLE (or already selected) berths can be toggled. */
export const Berth = forwardRef<HTMLButtonElement, BerthProps>(function Berth(
  {
    coachLabel,
    number,
    type,
    status,
    selected = false,
    selectable = false,
    quota,
    pulse,
    onToggle,
    className,
    ...rest
  },
  ref,
) {
  const visual: SeatStatus = selected ? 'SELECTED' : status;
  const { label, icon: Icon, classes } = SEAT_STYLES[visual];
  const interactive = selected || selectable || status === 'AVAILABLE';
  const tag = quota === 'LD' ? 'L' : quota === 'SS' ? 'SS' : null;
  const typeName = BERTH_NAMES[type] ?? type;
  return (
    <button
      ref={ref}
      type="button"
      aria-label={`Coach ${coachLabel} berth ${number}, ${typeName}, ${label.toLowerCase()}`}
      aria-pressed={interactive ? selected : undefined}
      aria-disabled={interactive ? undefined : true}
      data-status={visual}
      onClick={interactive ? onToggle : undefined}
      className={cn(
        'relative flex h-12 w-11 flex-col items-center justify-center rounded-md border-2 text-caption transition-colors duration-press',
        classes,
        interactive ? 'cursor-pointer hover:brightness-95' : 'cursor-not-allowed',
        pulse && 'animate-pulse-ring',
        className,
      )}
      {...rest}
    >
      {Icon && <Icon aria-hidden className="absolute left-0.5 top-0.5 h-3 w-3" />}
      <span className="font-mono text-small font-medium tabular-nums">{number}</span>
      <span aria-hidden className="text-[10px] leading-none">
        {type}
      </span>
      {tag && (
        <span
          aria-hidden
          className="absolute -right-1 -top-1 rounded-sm bg-accent px-1 font-mono text-[9px] font-semibold leading-tight text-slate-950"
        >
          {tag}
        </span>
      )}
    </button>
  );
});
