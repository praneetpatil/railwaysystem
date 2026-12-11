import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { BellOff } from 'lucide-react';
import { useState } from 'react';
import { adminApi, type Alert } from '@/api/admin';
import { toApiError } from '@/api/errors';
import { Badge, type BadgeVariant } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { EmptyState } from '@/components/ui/EmptyState';
import { ErrorState } from '@/components/ui/ErrorState';
import { Skeleton } from '@/components/ui/Skeleton';
import { notify } from '@/components/ui/Toast';

const SEVERITY: Record<string, BadgeVariant> = { INFO: 'info', WARNING: 'RAC', CRITICAL: 'WL' };

export function AlertsPage() {
  const [openOnly, setOpenOnly] = useState(true);
  const qc = useQueryClient();
  const alerts = useQuery({
    queryKey: ['alerts', openOnly],
    queryFn: () => adminApi.alerts(openOnly),
    refetchInterval: 15_000,
  });
  const ack = useMutation({
    mutationFn: (id: number) => adminApi.ackAlert(id),
    onSuccess: async () => {
      notify.success('Alert acknowledged');
      await qc.invalidateQueries({ queryKey: ['alerts'] });
      await qc.invalidateQueries({ queryKey: ['monitoring-summary'] });
    },
    onError: (err) => notify.error(toApiError(err).message),
  });

  return (
    <div className="flex flex-col gap-4">
      <h1 className="text-h1">Alerts</h1>
      <label className="flex min-h-11 cursor-pointer items-center gap-2 text-small">
        <input
          type="checkbox"
          className="h-4 w-4"
          checked={openOnly}
          onChange={(e) => setOpenOnly(e.target.checked)}
        />
        Only unacknowledged alerts
      </label>

      {alerts.isPending ? (
        <Skeleton aria-busy="true" className="h-48 w-full" />
      ) : alerts.isError ? (
        <ErrorState
          message={toApiError(alerts.error).message}
          onRetry={() => void alerts.refetch()}
        />
      ) : alerts.data.length === 0 ? (
        <EmptyState
          icon={BellOff}
          title={openOnly ? 'No open alerts' : 'No alerts yet'}
          description="Everything is quiet."
        />
      ) : (
        <ul className="flex flex-col gap-3">
          {alerts.data.map((a: Alert) => (
            <li key={a.alert_id}>
              <Card padding="sm" className="flex flex-wrap items-center justify-between gap-3">
                <div className="flex flex-col gap-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <Badge variant={SEVERITY[a.severity] ?? 'neutral'}>{a.severity}</Badge>
                    <span className="font-mono text-caption text-text-muted">{a.source}</span>
                    <time className="text-caption text-text-muted" dateTime={a.raised_at}>
                      {new Date(a.raised_at).toLocaleString()}
                    </time>
                  </div>
                  <p>{a.message}</p>
                  {a.acknowledged_at && (
                    <p className="text-caption text-text-muted">
                      Acknowledged by {a.acknowledged_by_email ?? 'someone'}
                    </p>
                  )}
                </div>
                {!a.acknowledged_at && (
                  <Button
                    size="sm"
                    variant="secondary"
                    aria-label={`Acknowledge alert ${a.alert_id}`}
                    loading={ack.isPending && ack.variables === a.alert_id}
                    onClick={() => ack.mutate(a.alert_id)}
                  >
                    Acknowledge
                  </Button>
                )}
              </Card>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
