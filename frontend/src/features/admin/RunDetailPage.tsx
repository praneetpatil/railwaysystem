import { useQuery, useQueryClient } from '@tanstack/react-query';
import { ArrowLeft } from 'lucide-react';
import { useState } from 'react';
import { Link, useParams, useSearchParams } from 'react-router-dom';
import { adminApi } from '@/api/admin';
import { catalogApi, type Berth } from '@/api/catalog';
import { toApiError } from '@/api/errors';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { EmptyState } from '@/components/ui/EmptyState';
import { ErrorState } from '@/components/ui/ErrorState';
import { Input } from '@/components/ui/Input';
import { LiveDot } from '@/components/ui/LiveDot';
import { SeatLegend } from '@/components/ui/SeatLegend';
import { Skeleton } from '@/components/ui/Skeleton';
import { Tabs } from '@/components/ui/Tabs';
import { notify } from '@/components/ui/Toast';
import { useAuth } from '@/features/auth/useAuth';
import { SeatMap } from '@/features/seatmap/SeatMap';
import { seatMapKey, useSeatSocket } from '@/features/seatmap/useSeatSocket';

/** Seat map of one run for admins: multi-select berths, then block or unblock with a reason. */
export function RunDetailPage() {
  const runId = Number(useParams().runId);
  const trainNo = useSearchParams()[0].get('train') ?? '';
  const { hasRole } = useAuth();
  const isAdmin = hasRole('ADMIN');
  const qc = useQueryClient();

  const [coachId, setCoachId] = useState<number | null>(null);
  const [selected, setSelected] = useState<Set<number>>(new Set());
  const [reason, setReason] = useState('');
  const [reasonError, setReasonError] = useState<string | undefined>();
  const [busy, setBusy] = useState(false);

  const route = useQuery({
    queryKey: ['admin-route', trainNo],
    queryFn: () => adminApi.route(trainNo),
    enabled: Boolean(trainNo),
  });
  const first = route.data?.[0]?.station_code ?? '';
  const last = route.data?.[route.data.length - 1]?.station_code ?? '';

  const coaches = useQuery({
    queryKey: ['admin-coaches', runId, first, last],
    queryFn: () => catalogApi.coaches(runId, { from: first, to: last }),
    enabled: Boolean(first && last),
  });
  const active = coachId ?? coaches.data?.[0]?.run_coach_id ?? null;

  const key = seatMapKey(runId, active ?? 0, first, last);
  const seatMap = useQuery({
    queryKey: key,
    queryFn: () => catalogApi.seatMap(runId, active as number, { from: first, to: last }),
    enabled: active !== null,
    staleTime: 60_000,
    refetchOnWindowFocus: false,
  });
  const { status: live } = useSeatSocket({
    runId,
    coachId: active,
    from: first,
    to: last,
  });

  const berths = seatMap.data?.berths ?? [];
  const chosen = berths.filter((b) => selected.has(b.seat_id));
  const toBlock = chosen.filter((b) => b.status === 'AVAILABLE');
  const toUnblock = chosen.filter((b) => b.status === 'BLOCKED');

  const toggle = (b: Berth) =>
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(b.seat_id)) next.delete(b.seat_id);
      else next.add(b.seat_id);
      return next;
    });

  const apply = async (kind: 'block' | 'unblock') => {
    if (reason.trim().length < 3) {
      setReasonError('Give a reason (at least 3 characters)');
      return;
    }
    setReasonError(undefined);
    const ids = (kind === 'block' ? toBlock : toUnblock).map((b) => b.seat_id);
    setBusy(true);
    try {
      const changed =
        kind === 'block'
          ? await adminApi.block(runId, ids, reason.trim())
          : await adminApi.unblock(runId, ids, reason.trim());
      notify.success(`${changed} berth${changed === 1 ? '' : 's'} ${kind}ed`);
      setSelected(new Set());
      setReason('');
      await qc.invalidateQueries({ queryKey: key });
      await qc.invalidateQueries({ queryKey: ['admin-coaches', runId] });
    } catch (err) {
      notify.error(toApiError(err).message);
    } finally {
      setBusy(false);
    }
  };

  if (!trainNo) {
    return (
      <EmptyState
        title="Open a run from the list"
        description="Seats are shown for a chosen run."
        action={
          <Link to="/admin/runs" className="text-primary underline">
            Back to runs
          </Link>
        }
      />
    );
  }

  return (
    <div className="flex flex-col gap-4">
      <Link to="/admin/runs" className="inline-flex items-center gap-1 text-small text-primary">
        <ArrowLeft aria-hidden className="h-4 w-4" />
        All runs
      </Link>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-h1">
          Run {runId} <span className="font-mono text-h3 text-text-muted">{trainNo}</span>
        </h1>
        <LiveDot status={live} />
      </div>

      {route.isPending || coaches.isPending ? (
        <Skeleton aria-busy="true" className="h-64 w-full" />
      ) : route.isError || coaches.isError ? (
        <ErrorState
          message={toApiError(route.error ?? coaches.error).message}
          onRetry={() => {
            void route.refetch();
            void coaches.refetch();
          }}
        />
      ) : (
        <>
          <Tabs
            label="Coaches"
            value={String(active)}
            onChange={(id) => {
              setCoachId(Number(id));
              setSelected(new Set());
            }}
            tabs={(coaches.data ?? []).map((c) => ({
              id: String(c.run_coach_id),
              label: `${c.coach_label} (${c.class_code})`,
              content: seatMap.isPending ? (
                <Skeleton aria-busy="true" className="h-64 w-full" />
              ) : seatMap.isError ? (
                <ErrorState message={toApiError(seatMap.error).message} />
              ) : (
                <SeatMap
                  adminMode
                  coachLabel={seatMap.data.coach_label}
                  berths={berths}
                  selected={selected}
                  onToggle={toggle}
                />
              ),
            }))}
          />
          <SeatLegend />
          <Card className="flex flex-col gap-3" aria-label="Block or unblock berths">
            <p role="status" className="text-small">
              {chosen.length} selected: {toBlock.length} available, {toUnblock.length} blocked
            </p>
            <Input
              label="Reason"
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              error={reasonError}
              hint="Recorded in the audit log"
              disabled={!isAdmin}
            />
            {isAdmin ? (
              <div className="flex flex-wrap gap-3">
                <Button
                  variant="danger"
                  loading={busy}
                  disabled={toBlock.length === 0}
                  onClick={() => void apply('block')}
                >
                  Block {toBlock.length} {toBlock.length === 1 ? 'berth' : 'berths'}
                </Button>
                <Button
                  variant="secondary"
                  loading={busy}
                  disabled={toUnblock.length === 0}
                  onClick={() => void apply('unblock')}
                >
                  Unblock {toUnblock.length} {toUnblock.length === 1 ? 'berth' : 'berths'}
                </Button>
              </div>
            ) : (
              <p className="text-small text-text-muted">Only admins can block or unblock berths.</p>
            )}
          </Card>
        </>
      )}
    </div>
  );
}
