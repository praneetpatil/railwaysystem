import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { adminApi, type Isolation, type Strategy } from '@/api/admin';
import { toApiError } from '@/api/errors';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { Dialog } from '@/components/ui/Dialog';
import { ErrorState } from '@/components/ui/ErrorState';
import { Select } from '@/components/ui/Select';
import { Skeleton } from '@/components/ui/Skeleton';
import { notify } from '@/components/ui/Toast';
import { useAuth } from '@/features/auth/useAuth';
import { cn } from '@/lib/cn';

export const STRATEGIES: { id: Strategy; title: string; blurb: string }[] = [
  {
    id: 'GLOBAL',
    title: 'Global lock',
    blurb: 'One lock for the whole run: simplest and safest, but every booking waits in line.',
  },
  {
    id: 'FINE_GRAINED',
    title: 'Fine-grained locks',
    blurb: 'A lock per seat segment, taken in a fixed order, so unrelated bookings run together.',
  },
  {
    id: 'PESSIMISTIC_2PL',
    title: 'Pessimistic 2PL',
    blurb: 'Row locks held until commit (SELECT ... FOR UPDATE): no conflicts, waits can deadlock.',
  },
  {
    id: 'OPTIMISTIC',
    title: 'Optimistic versioning',
    blurb: 'No locks while reading; a version check at write time retries the loser.',
  },
];

const ISOLATIONS: { value: Isolation; label: string }[] = [
  { value: 'READ_COMMITTED', label: 'Read committed' },
  { value: 'REPEATABLE_READ', label: 'Repeatable read' },
  { value: 'SERIALIZABLE', label: 'Serializable' },
];

export function StrategyPage() {
  const qc = useQueryClient();
  const { hasRole } = useAuth();
  const isAdmin = hasRole('ADMIN');
  const cfg = useQuery({ queryKey: ['concurrency-config'], queryFn: () => adminApi.config() });
  const [strategy, setStrategy] = useState<Strategy | null>(null);
  const [isolation, setIsolation] = useState<Isolation | null>(null);
  const [confirm, setConfirm] = useState(false);

  const save = useMutation({
    mutationFn: () =>
      adminApi.setConfig({
        strategy: strategy ?? cfg.data!.strategy,
        isolation: isolation ?? cfg.data!.isolation,
      }),
    onSuccess: async (saved) => {
      notify.success(`Now using ${saved.strategy} at ${saved.isolation}`);
      setConfirm(false);
      setStrategy(null);
      setIsolation(null);
      await qc.invalidateQueries({ queryKey: ['concurrency-config'] });
      await qc.invalidateQueries({ queryKey: ['monitoring-summary'] });
    },
    onError: (err) => {
      setConfirm(false);
      notify.error(toApiError(err).message);
    },
  });

  if (cfg.isPending) return <Skeleton aria-busy="true" className="h-64 w-full" />;
  if (cfg.isError) {
    return (
      <ErrorState message={toApiError(cfg.error).message} onRetry={() => void cfg.refetch()} />
    );
  }

  const chosenStrategy = strategy ?? cfg.data.strategy;
  const chosenIsolation = isolation ?? cfg.data.isolation;
  const changed = chosenStrategy !== cfg.data.strategy || chosenIsolation !== cfg.data.isolation;

  return (
    <div className="flex flex-col gap-6">
      <div>
        <h1 className="text-h1">Concurrency strategy</h1>
        <p className="text-small text-text-muted">
          Active now: <Badge variant="info">{cfg.data.strategy}</Badge> at{' '}
          <Badge variant="neutral">{cfg.data.isolation}</Badge>
        </p>
      </div>

      <fieldset disabled={!isAdmin} className="grid gap-4 sm:grid-cols-2">
        <legend className="sr-only">Strategy</legend>
        {STRATEGIES.map((s) => (
          // the label text lives in the nested spans below (the lint rule only looks one level deep)
          // eslint-disable-next-line jsx-a11y/label-has-associated-control
          <label
            key={s.id}
            className={cn(
              'flex cursor-pointer gap-3 rounded-lg border-2 p-4',
              chosenStrategy === s.id
                ? 'border-primary bg-primary-soft'
                : 'border-border bg-surface',
            )}
          >
            <input
              type="radio"
              name="strategy"
              value={s.id}
              checked={chosenStrategy === s.id}
              onChange={() => setStrategy(s.id)}
              className="mt-1 h-4 w-4"
            />
            <span>
              <span className="block font-semibold">{s.title}</span>
              <span className="block font-mono text-caption text-text-muted">{s.id}</span>
              <span className="mt-1 block text-small">{s.blurb}</span>
            </span>
          </label>
        ))}
      </fieldset>

      <Card className="flex max-w-md flex-col gap-4">
        <Select
          label="Isolation level"
          options={ISOLATIONS}
          value={chosenIsolation}
          disabled={!isAdmin}
          onChange={(e) => setIsolation(e.target.value as Isolation)}
        />
        {isAdmin ? (
          <Button disabled={!changed} onClick={() => setConfirm(true)}>
            Apply changes
          </Button>
        ) : (
          <p className="text-small text-text-muted">Only admins can change the strategy.</p>
        )}
      </Card>

      <Dialog
        open={confirm}
        onClose={() => setConfirm(false)}
        title="Switch concurrency strategy?"
        description={`New bookings will use ${chosenStrategy} at ${chosenIsolation}. Running bookings finish with the old setting.`}
        footer={
          <>
            <Button variant="secondary" onClick={() => setConfirm(false)}>
              Cancel
            </Button>
            <Button loading={save.isPending} onClick={() => save.mutate()}>
              Switch now
            </Button>
          </>
        }
      />
    </div>
  );
}
