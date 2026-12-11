import { useQuery } from '@tanstack/react-query';
import { ArrowRight } from 'lucide-react';
import { useState, type FormEvent } from 'react';
import { adminApi, type Deadlock } from '@/api/admin';
import { toApiError } from '@/api/errors';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { EmptyState } from '@/components/ui/EmptyState';
import { ErrorState } from '@/components/ui/ErrorState';
import { Input } from '@/components/ui/Input';
import { Skeleton } from '@/components/ui/Skeleton';

const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

const asList = (v: unknown): string[] => (Array.isArray(v) ? v.map(String) : []);

/**
 * App-detected cycles are parallel lists: ``resources[i]`` is what ``txns[i]`` waits for, held
 * by the next txn. Postgres reports process ids plus free-text detail lines instead.
 */
export function CycleChain({ d }: { d: Deadlock }) {
  const txns = asList(d.cycle_txns);
  const resources = asList(d.cycle_resources);
  if (d.detected_by !== 'APP_WAIT_FOR_GRAPH' || resources.length !== txns.length) {
    return (
      <div className="flex flex-col gap-1 font-mono text-caption">
        <p>Involved: {txns.join(', ') || '-'}</p>
        {resources.map((line, i) => (
          <p key={i} className="text-text-muted">
            {line}
          </p>
        ))}
      </div>
    );
  }
  return (
    <ol aria-label="Deadlock cycle" className="flex flex-col gap-1 font-mono text-caption">
      {txns.map((t, i) => (
        <li key={`${t}-${i}`} className="flex flex-wrap items-center gap-2">
          <span title={t}>txn {t.slice(0, 8)}</span>
          <ArrowRight aria-hidden className="h-3 w-3" />
          <span className="text-text-muted">waits for</span>
          <span>{resources[i]}</span>
          <ArrowRight aria-hidden className="h-3 w-3" />
          <span title={txns[(i + 1) % txns.length]}>
            txn {(txns[(i + 1) % txns.length] ?? '').slice(0, 8)}
          </span>
        </li>
      ))}
    </ol>
  );
}

function LockEvents() {
  const [text, setText] = useState('');
  const [txn, setTxn] = useState('');
  const [error, setError] = useState<string | undefined>();
  const events = useQuery({
    queryKey: ['lock-events', txn],
    queryFn: () => adminApi.lockEvents(txn || undefined),
    retry: false,
  });
  const onSubmit = (e: FormEvent) => {
    e.preventDefault();
    const v = text.trim();
    if (v && !UUID_RE.test(v)) {
      setError('A transaction id looks like 3f2b8c1e-....-....-....-............');
      return;
    }
    setError(undefined);
    setTxn(v);
  };

  return (
    <section aria-label="Lock events" className="flex flex-col gap-3">
      <h2 className="text-h2">Lock events</h2>
      <form onSubmit={onSubmit} noValidate className="flex flex-wrap items-start gap-3">
        <Input
          label="Transaction id"
          value={text}
          onChange={(e) => setText(e.target.value)}
          error={error}
          placeholder="Leave empty for the newest events"
        />
        <Button type="submit" className="mt-7">
          Search
        </Button>
      </form>
      {events.isPending ? (
        <Skeleton aria-busy="true" className="h-32 w-full" />
      ) : events.isError ? (
        <ErrorState message={toApiError(events.error).message} />
      ) : events.data.length === 0 ? (
        <p className="text-small text-text-muted">No lock events found.</p>
      ) : (
        <div className="max-h-96 overflow-auto rounded-lg border border-border">
          <table className="w-full text-left text-small">
            <caption className="sr-only">Lock events</caption>
            <thead className="sticky top-0 bg-surface">
              <tr className="text-text-muted">
                <th className="p-2 font-medium">Time</th>
                <th className="p-2 font-medium">Event</th>
                <th className="p-2 font-medium">Resource</th>
                <th className="p-2 text-right font-medium">Wait ms</th>
                <th className="p-2 font-medium">Txn</th>
              </tr>
            </thead>
            <tbody>
              {events.data.map((ev) => (
                <tr key={ev.lock_event_id} className="border-t border-border">
                  <td className="p-2 font-mono">{new Date(ev.event_at).toLocaleTimeString()}</td>
                  <td className="p-2">
                    <Badge
                      variant={
                        ev.event_type === 'TIMEOUT' || ev.event_type === 'ABORTED'
                          ? 'WL'
                          : 'neutral'
                      }
                    >
                      {ev.event_type}
                    </Badge>
                  </td>
                  <td className="p-2 font-mono">{ev.resource_key}</td>
                  <td className="p-2 text-right font-mono">{ev.wait_ms ?? '-'}</td>
                  <td className="p-2 font-mono">{ev.txn_id.slice(0, 8)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

export function DeadlocksPage() {
  const deadlocks = useQuery({ queryKey: ['deadlocks'], queryFn: () => adminApi.deadlocks() });
  return (
    <div className="flex flex-col gap-8">
      <section aria-label="Deadlocks" className="flex flex-col gap-3">
        <h1 className="text-h1">Deadlocks</h1>
        {deadlocks.isPending ? (
          <Skeleton aria-busy="true" className="h-32 w-full" />
        ) : deadlocks.isError ? (
          <ErrorState
            message={toApiError(deadlocks.error).message}
            onRetry={() => void deadlocks.refetch()}
          />
        ) : deadlocks.data.length === 0 ? (
          <EmptyState title="No deadlocks recorded" description="Nothing has deadlocked." />
        ) : (
          <ul className="flex flex-col gap-3">
            {deadlocks.data.map((d) => (
              <li key={d.deadlock_id}>
                <Card padding="sm">
                  <details>
                    <summary className="flex min-h-9 cursor-pointer flex-wrap items-center gap-2">
                      <span className="font-mono">#{d.deadlock_id}</span>
                      <time className="text-small text-text-muted" dateTime={d.detected_at}>
                        {new Date(d.detected_at).toLocaleString()}
                      </time>
                      <Badge variant="neutral">{d.detected_by}</Badge>
                      <span className="text-small">
                        {d.victim_retried ? 'victim retried' : 'victim not retried'}
                      </span>
                    </summary>
                    <div className="mt-3 flex flex-col gap-2">
                      <p className="text-small">
                        Victim: <span className="font-mono">{d.victim_txn_id}</span>
                      </p>
                      <CycleChain d={d} />
                    </div>
                  </details>
                </Card>
              </li>
            ))}
          </ul>
        )}
      </section>
      <LockEvents />
    </div>
  );
}
