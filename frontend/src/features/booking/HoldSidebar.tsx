import type { HoldStatus } from '@/api/booking';
import { Card } from '@/components/ui/Card';
import { FareSummary } from './FareSummary';

/** Train, journey, held berths and the fare: shown beside the passenger and payment steps. */
export function HoldSidebar({ hold }: { hold: HoldStatus }) {
  return (
    <aside aria-label="Your journey" className="flex flex-col gap-4">
      <Card className="flex flex-col gap-1">
        <h2 className="text-h3 font-semibold">
          {hold.train_name}{' '}
          <span className="font-mono text-small font-normal text-text-muted">{hold.train_no}</span>
        </h2>
        <p className="text-small">
          {hold.from_station} → {hold.to_station} · {hold.class_code} · {hold.quota_code}
        </p>
        <p className="text-small text-text-muted">{hold.journey_date}</p>
        <p className="mt-2 text-small">
          Held berths:{' '}
          <span className="font-mono">{hold.seats.map((s) => s.label).join(', ') || '-'}</span>
        </p>
      </Card>
      <FareSummary quote={hold.fare_quote} />
    </aside>
  );
}
