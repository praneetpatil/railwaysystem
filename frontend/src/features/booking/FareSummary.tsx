import type { FareQuote } from '@/api/booking';
import { Card } from '@/components/ui/Card';
import { formatMoney } from '@/lib/format';

export interface FareSummaryProps {
  quote: FareQuote;
  /** One line above the breakup, e.g. "Rani Chennamma Express · SBC → BGM · SL". */
  title?: string;
}

/** Per-passenger fare breakup and the group total. */
export function FareSummary({ quote, title }: FareSummaryProps) {
  const f = quote.per_passenger;
  const lines: [string, string][] = [
    ['Base fare', f.base],
    ['Reservation fee', f.reservation_fee],
    ['Superfast charge', f.superfast_charge],
    ['Tatkal charge', f.tatkal_charge],
    ['GST', f.gst],
  ];
  return (
    <Card aria-label="Fare summary" className="flex flex-col gap-3">
      <h2 className="text-h3 font-semibold">Fare summary</h2>
      {title && <p className="text-small text-text-muted">{title}</p>}
      <dl className="flex flex-col gap-1 text-small">
        {lines
          .filter(([, v]) => Number(v) > 0)
          .map(([k, v]) => (
            <div key={k} className="flex justify-between">
              <dt className="text-text-muted">{k}</dt>
              <dd className="font-mono tabular-nums">{formatMoney(v)}</dd>
            </div>
          ))}
        <div className="flex justify-between border-t border-border pt-2">
          <dt>Per passenger</dt>
          <dd className="font-mono tabular-nums">{formatMoney(f.total)}</dd>
        </div>
        <div className="flex justify-between">
          <dt>Passengers</dt>
          <dd className="font-mono tabular-nums">× {quote.pax_count}</dd>
        </div>
        <div className="flex justify-between text-body font-semibold">
          <dt>Total</dt>
          <dd className="font-mono tabular-nums">{formatMoney(quote.total)}</dd>
        </div>
      </dl>
    </Card>
  );
}
