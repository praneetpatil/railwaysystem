import { cn } from '@/lib/cn';
import { SEAT_STATUS_ORDER, SEAT_STYLES } from './seatStyles';

export interface SeatLegendProps {
  className?: string;
}

/** Key to the seat map: colour, icon and label for every status, plus the L / SS quota tags. */
export function SeatLegend({ className }: SeatLegendProps) {
  return (
    <ul
      aria-label="Seat legend"
      className={cn('flex flex-wrap gap-x-4 gap-y-2 text-small', className)}
    >
      {SEAT_STATUS_ORDER.map((status) => {
        const { label, icon: Icon, classes } = SEAT_STYLES[status];
        return (
          <li key={status} className="flex items-center gap-2" data-status={status}>
            <span
              aria-hidden
              className={cn('flex h-6 w-6 items-center justify-center rounded-sm border', classes)}
            >
              {Icon && <Icon className="h-3.5 w-3.5" />}
            </span>
            {label}
          </li>
        );
      })}
      {[
        ['L', 'Ladies'],
        ['SS', 'Senior citizen'],
      ].map(([tag, name]) => (
        <li key={tag} className="flex items-center gap-2 text-text-muted">
          <span aria-hidden className="rounded-sm border border-border px-1 font-mono text-caption">
            {tag}
          </span>
          {name}
        </li>
      ))}
    </ul>
  );
}
