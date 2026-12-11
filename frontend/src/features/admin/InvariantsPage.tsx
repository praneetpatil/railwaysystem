import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { CircleCheck, TriangleAlert } from 'lucide-react';
import { adminApi } from '@/api/admin';
import { toApiError } from '@/api/errors';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { ErrorState } from '@/components/ui/ErrorState';
import { Skeleton } from '@/components/ui/Skeleton';
import { notify } from '@/components/ui/Toast';

const EXPLAIN: Record<string, string> = {
  DOUBLE_BOOKING: 'One berth segment belongs to two passengers',
  CAPACITY_MISMATCH: 'Counted seats differ from the class capacity',
  ORPHAN_HOLD: 'A seat is held but its hold is gone',
  WL_ORDER_BROKEN: 'Waitlist positions are out of order',
  CNF_WITHOUT_SEAT: 'A confirmed passenger has no berth',
};

export function InvariantsPage() {
  const qc = useQueryClient();
  const open = useQuery({
    queryKey: ['violations', 'open'],
    queryFn: () => adminApi.violations(true),
    refetchInterval: 30_000,
  });
  const run = useMutation({
    mutationFn: () => adminApi.runInvariants(),
    onSuccess: async (r) => {
      notify.success(
        r.found === 0 ? 'All checks passed' : `${r.found} violation(s) found, ${r.new} new`,
      );
      await qc.invalidateQueries({ queryKey: ['violations'] });
      await qc.invalidateQueries({ queryKey: ['monitoring-summary'] });
    },
    onError: (err) => notify.error(toApiError(err).message),
  });

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-h1">Invariants</h1>
        <Button loading={run.isPending} onClick={() => run.mutate()}>
          Run now
        </Button>
      </div>

      {open.isPending ? (
        <Skeleton aria-busy="true" className="h-48 w-full" />
      ) : open.isError ? (
        <ErrorState message={toApiError(open.error).message} onRetry={() => void open.refetch()} />
      ) : open.data.length === 0 ? (
        <Card
          role="status"
          className="flex flex-col items-center gap-3 border-success/40 bg-success/10 py-12 text-center"
        >
          <CircleCheck aria-hidden className="h-16 w-16 text-success" />
          <p className="font-mono text-display text-success">0 violations</p>
          <p className="text-small text-text-muted">
            No double bookings, orphan holds or waitlist errors were found.
          </p>
        </Card>
      ) : (
        <section aria-label="Open violations" className="flex flex-col gap-3">
          <p role="alert" className="flex items-center gap-2 font-semibold text-danger">
            <TriangleAlert aria-hidden className="h-5 w-5" />
            {open.data.length} open {open.data.length === 1 ? 'violation' : 'violations'}
          </p>
          <ul className="flex flex-col gap-3">
            {open.data.map((v) => (
              <li key={v.violation_id}>
                <Card padding="sm" className="flex flex-col gap-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <Badge variant="WL">{v.invariant_code}</Badge>
                    {v.run_id != null && (
                      <span className="font-mono text-caption">run {v.run_id}</span>
                    )}
                    <time className="text-caption text-text-muted" dateTime={v.detected_at}>
                      {new Date(v.detected_at).toLocaleString()}
                    </time>
                  </div>
                  <p className="text-small">{EXPLAIN[v.invariant_code] ?? v.invariant_code}</p>
                  <pre className="overflow-x-auto rounded-md bg-bg p-2 font-mono text-caption">
                    {JSON.stringify(v.details, null, 2)}
                  </pre>
                </Card>
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}
