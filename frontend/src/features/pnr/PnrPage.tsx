import { useQuery } from '@tanstack/react-query';
import { useState, type FormEvent } from 'react';
import { useSearchParams } from 'react-router-dom';
import { bookingApi } from '@/api/booking';
import { toApiError } from '@/api/errors';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { ErrorState } from '@/components/ui/ErrorState';
import { Input } from '@/components/ui/Input';
import { Skeleton } from '@/components/ui/Skeleton';
import { PaxBadge } from '@/features/bookings/statusBadge';

export const PNR_RE = /^\d{10}$/;

export function PnrPage() {
  const [params, setParams] = useSearchParams();
  const active = params.get('pnr') ?? '';
  const [text, setText] = useState(active);
  const [error, setError] = useState<string | undefined>();

  const q = useQuery({
    queryKey: ['pnr', active],
    queryFn: () => bookingApi.pnrStatus(active),
    enabled: PNR_RE.test(active),
    retry: false,
  });

  const onSubmit = (e: FormEvent) => {
    e.preventDefault();
    const pnr = text.replace(/\s/g, '');
    if (!PNR_RE.test(pnr)) {
      setError('Enter the 10-digit PNR from your ticket');
      return;
    }
    setError(undefined);
    setParams({ pnr });
  };

  const first = q.data?.[0];
  return (
    <div className="mx-auto flex max-w-2xl flex-col gap-6 py-6">
      <h1 className="text-h1">PNR status</h1>
      <Card>
        <form onSubmit={onSubmit} noValidate className="flex flex-col gap-4">
          <Input
            label="PNR number"
            inputMode="numeric"
            maxLength={10}
            autoComplete="off"
            className="font-mono tracking-widest"
            value={text}
            onChange={(e) => setText(e.target.value.replace(/\D/g, ''))}
            hint="10 digits"
            error={error}
          />
          <Button type="submit" size="lg">
            Check status
          </Button>
        </form>
      </Card>

      {PNR_RE.test(active) &&
        (q.isPending ? (
          <Skeleton aria-busy="true" className="h-40 w-full" />
        ) : q.isError ? (
          <ErrorState title="PNR not found" message={toApiError(q.error).message} />
        ) : (
          <Card aria-label="PNR result" className="flex flex-col gap-3">
            {first && (
              <div>
                <h2 className="text-h3 font-semibold">
                  {first.train_name}{' '}
                  <span className="font-mono text-small font-normal text-text-muted">
                    {first.train_no}
                  </span>
                </h2>
                <p className="text-small text-text-muted">
                  {first.journey_date} · {first.class_code} · PNR{' '}
                  <span className="font-mono">{first.pnr}</span>
                </p>
              </div>
            )}
            <div className="overflow-x-auto">
              <table className="w-full text-left text-small">
                <caption className="sr-only">Passenger status</caption>
                <thead>
                  <tr className="border-b border-border text-text-muted">
                    <th className="py-2 pr-3 font-medium">#</th>
                    <th className="py-2 pr-3 font-medium">Passenger</th>
                    <th className="py-2 pr-3 font-medium">Booking status</th>
                    <th className="py-2 font-medium">Current status</th>
                  </tr>
                </thead>
                <tbody>
                  {q.data.map((r) => (
                    <tr key={r.pax_seq} className="border-b border-border last:border-0">
                      <td className="py-2 pr-3 font-mono">{r.pax_seq}</td>
                      <td className="py-2 pr-3">{r.name}</td>
                      <td className="py-2 pr-3">{r.booking_status}</td>
                      <td className="py-2">
                        <PaxBadge status={r.current_status} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Card>
        ))}
    </div>
  );
}
