import { Link } from 'react-router-dom';
import type { ClassOption, SearchResult } from '@/api/catalog';
import { Badge, type BadgeVariant } from '@/components/ui/Badge';
import { Card } from '@/components/ui/Card';
import { formatDuration, formatMoney, formatTime } from '@/lib/format';

const STATUS_BADGE: Record<ClassOption['availability']['status'], BadgeVariant> = {
  AVAILABLE: 'CNF',
  RAC: 'RAC',
  WL: 'WL',
  REGRET: 'CAN',
};

/** Text that names the status (colour is never the only signal). */
export function availabilityText(a: ClassOption['availability']): string {
  switch (a.status) {
    case 'AVAILABLE':
      return `Available ${a.available}`;
    case 'RAC':
      return `RAC ${a.rac}`;
    case 'WL':
      return `WL ${a.wl}`;
    default:
      return 'Regret';
  }
}

export interface TrainCardProps {
  train: SearchResult;
  quota: string;
}

/** One train: times, duration, and a tile per class with fare and live availability. */
export function TrainCard({ train, quota }: TrainCardProps) {
  const seatsUrl = (cls: string) =>
    `/runs/${train.run_id}/seats?${new URLSearchParams({
      from: train.from.code,
      to: train.to.code,
      class: cls,
      quota,
    }).toString()}`;
  const nextDay = train.to.day_offset - train.from.day_offset;

  return (
    <Card aria-label={`${train.train_no} ${train.train_name}`} className="flex flex-col gap-4">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h3 className="text-h3 font-semibold">
            {train.train_name}{' '}
            <span className="font-mono text-small font-normal text-text-muted">
              {train.train_no}
            </span>
          </h3>
          <p className="text-small text-text-muted">{train.train_type}</p>
        </div>
        {quota === 'TQ' && <Badge variant="TATKAL" />}
      </div>

      <div className="flex items-center gap-4">
        <div>
          <p className="font-mono text-h2 tabular-nums">{formatTime(train.from.departure)}</p>
          <p className="text-small text-text-muted">{train.from.code}</p>
        </div>
        <div className="flex-1 text-center text-small text-text-muted">
          <div aria-hidden className="border-t border-dashed border-border" />
          {formatDuration(train.duration_minutes)} · {train.distance_km} km
        </div>
        <div className="text-right">
          <p className="font-mono text-h2 tabular-nums">
            {formatTime(train.to.arrival)}
            {nextDay > 0 && <sup className="ml-0.5 text-caption">+{nextDay}</sup>}
          </p>
          <p className="text-small text-text-muted">{train.to.code}</p>
        </div>
      </div>

      {train.classes.length === 0 ? (
        <p className="text-small text-text-muted">No seats are sold for this quota.</p>
      ) : (
        <ul className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-4">
          {train.classes.map((c) => (
            <li key={c.class_code}>
              <Link
                to={seatsUrl(c.class_code)}
                aria-label={`${c.class_code}, ${availabilityText(c.availability)}, fare ${formatMoney(c.fare)}`}
                className="flex min-h-14 flex-col gap-1 rounded-md border border-border bg-surface p-2 hover:bg-primary-soft"
              >
                <span className="flex items-center justify-between">
                  <span className="font-semibold">{c.class_code}</span>
                  <span className="font-mono text-small tabular-nums">{formatMoney(c.fare)}</span>
                </span>
                <Badge variant={STATUS_BADGE[c.availability.status]}>
                  {availabilityText(c.availability)}
                </Badge>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}
