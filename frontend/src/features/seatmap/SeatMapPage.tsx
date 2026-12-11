import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Minus, Plus } from 'lucide-react';
import { useCallback, useEffect, useRef, useState } from 'react';
import { useLocation, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { bookingApi } from '@/api/booking';
import { catalogApi, type Berth, type SeatMapData } from '@/api/catalog';
import { toApiError, type ApiError } from '@/api/errors';
import { ButtonLink } from '@/components/ui/ButtonLink';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { Dialog } from '@/components/ui/Dialog';
import { EmptyState } from '@/components/ui/EmptyState';
import { ErrorState } from '@/components/ui/ErrorState';
import { LiveDot } from '@/components/ui/LiveDot';
import { SeatLegend } from '@/components/ui/SeatLegend';
import { Skeleton } from '@/components/ui/Skeleton';
import { Tabs } from '@/components/ui/Tabs';
import { notify } from '@/components/ui/Toast';
import { useAuth } from '@/features/auth/useAuth';
import { SeatMap } from './SeatMap';
import { markHeldByMe, rollbackHeld } from './seatState';
import { seatMapKey, useSeatSocket } from './useSeatSocket';

export const MAX_PAX = 6;
const NO_BERTHS: Berth[] = [];

/** Berth numbers as text, e.g. "23" or "23, 24 and 25". */
export function berthNames(berths: Berth[]): string {
  const n = berths.map((b) => String(b.berth_no));
  return n.length <= 1 ? (n[0] ?? '') : `${n.slice(0, -1).join(', ')} and ${n[n.length - 1]}`;
}

interface NoSeats {
  status: string;
  rac: number;
  wl: number;
}

export function SeatMapPage() {
  const { runId: runParam } = useParams();
  const runId = Number(runParam);
  const [params] = useSearchParams();
  const from = params.get('from') ?? '';
  const to = params.get('to') ?? '';
  const cls = params.get('class') ?? '';
  const quota = params.get('quota') ?? 'GN';

  const qc = useQueryClient();
  const navigate = useNavigate();
  const location = useLocation();
  const { user, status: authStatus } = useAuth();

  const [coachId, setCoachId] = useState<number | null>(null);
  const [count, setCount] = useState(1);
  const [auto, setAuto] = useState(false);
  const [selected, setSelected] = useState<Set<number>>(new Set());
  const [pulsing, setPulsing] = useState<Set<number>>(new Set());
  const [noSeats, setNoSeats] = useState<NoSeats | null>(null);
  const idemKey = useRef<string>(crypto.randomUUID());

  const coaches = useQuery({
    queryKey: ['coaches', runId, from, to, cls],
    queryFn: () => catalogApi.coaches(runId, { from, to }, cls || undefined),
    enabled: Boolean(runId && from && to),
  });
  const activeCoach = coachId ?? coaches.data?.[0]?.run_coach_id ?? null;

  const mapKey = seatMapKey(runId, activeCoach ?? 0, from, to);
  const seatMap = useQuery({
    queryKey: mapKey,
    queryFn: () => catalogApi.seatMap(runId, activeCoach as number, { from, to }),
    enabled: activeCoach !== null,
    staleTime: 60_000,
    refetchOnWindowFocus: false,
  });

  const onChanged = useCallback((ids: number[]) => {
    setPulsing(new Set(ids));
    window.setTimeout(() => setPulsing(new Set()), 300);
  }, []);
  const { status: live } = useSeatSocket({ runId, coachId: activeCoach, from, to, onChanged });

  const berths = seatMap.data?.berths ?? NO_BERTHS;

  // A selected berth that someone else just took: drop it and say so.
  useEffect(() => {
    if (selected.size === 0) return;
    const lost = berths.filter(
      (b) => selected.has(b.seat_id) && b.status !== 'AVAILABLE' && !b.is_mine,
    );
    if (lost.length === 0) return;
    setSelected((prev) => {
      const next = new Set(prev);
      lost.forEach((b) => next.delete(b.seat_id));
      return next;
    });
    lost.forEach((b) => notify.error(`Berth ${b.berth_no} was just taken by another passenger`));
  }, [berths, selected]);

  const changeCount = (n: number) => {
    const c = Math.min(Math.max(n, 1), MAX_PAX);
    setCount(c);
    setSelected((prev) => new Set([...prev].slice(0, c)));
  };

  const toggle = (b: Berth) => {
    if (hold.isPending) return;
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(b.seat_id)) {
        next.delete(b.seat_id);
      } else if (next.size >= count) {
        notify.info(`You are booking for ${count}. Deselect a berth or add a passenger first.`);
      } else {
        next.add(b.seat_id);
      }
      return next;
    });
  };

  const hold = useMutation({
    mutationFn: (seatIds: number[]) =>
      bookingApi.createHold(
        {
          run_id: runId,
          from_station: from,
          to_station: to,
          class_code: cls || seatMap.data?.class_code || '',
          quota_code: quota,
          // Passenger details are collected on the next page; the hold only needs a head count.
          passengers: Array.from({ length: count }, (_, i) => ({
            name: `Passenger ${i + 1}`,
            age: 30,
            gender: user?.gender ?? 'M',
            berth_preference: 'NONE' as const,
          })),
          ...(auto ? { auto_allocate: true } : { seat_ids: seatIds }),
        },
        idemKey.current,
      ),
    onMutate: async (seatIds) => {
      await qc.cancelQueries({ queryKey: mapKey });
      const previous = qc.getQueryData<SeatMapData>(mapKey);
      if (!auto && previous) qc.setQueryData(mapKey, markHeldByMe(previous, seatIds));
      return { previous, seatIds };
    },
    onSuccess: (h) => {
      notify.success('Seats held for 10 minutes');
      navigate(`/book/${h.hold_id}/passengers`);
    },
    onError: (err, seatIds, ctx) => {
      idemKey.current = crypto.randomUUID(); // a failed attempt must not be replayed
      qc.setQueryData<SeatMapData>(mapKey, (old) => (old ? rollbackHeld(old, seatIds) : old));
      const e = toApiError(err) as ApiError;
      if (e.code === 'SEAT_TAKEN') {
        const ids = Array.isArray(e.details?.seat_ids) ? (e.details.seat_ids as number[]) : [];
        const named = (ctx?.previous?.berths ?? berths).filter((b) =>
          ids.length ? ids.includes(b.seat_id) : seatIds.includes(b.seat_id),
        );
        const text = named.length ? berthNames(named) : '';
        notify.error(
          named.length === 1
            ? `Berth ${text} was just taken by another passenger`
            : text
              ? `Berths ${text} were just taken by other passengers`
              : e.message,
        );
        // keep the berths that are still free selected
        setSelected((prev) => new Set([...prev].filter((id) => !ids.includes(id))));
        void qc.invalidateQueries({ queryKey: mapKey });
      } else if (e.code === 'NO_SEATS') {
        const d = (e.details ?? {}) as Partial<NoSeats>;
        setNoSeats({ status: d.status ?? 'WL', rac: d.rac ?? 0, wl: d.wl ?? 0 });
      } else {
        notify.error(e.message);
      }
    },
  });

  const onHold = () => {
    if (authStatus !== 'authenticated') {
      navigate(`/login?next=${encodeURIComponent(location.pathname + location.search)}`);
      return;
    }
    hold.mutate([...selected]);
  };

  if (!runId || !from || !to) {
    return (
      <EmptyState
        title="Choose a train first"
        description="Pick a train and class from the search results."
        action={<ButtonLink to="/search">Search trains</ButtonLink>}
      />
    );
  }

  const ready = auto || selected.size === count;
  const coachList = coaches.data ?? [];

  return (
    <div className="flex flex-col gap-6 py-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-h1">Choose your seats</h1>
          <p className="text-small text-text-muted">
            {from} → {to} · {cls || 'all classes'} · {quota}
          </p>
        </div>
        <LiveDot status={live} />
      </div>

      <Card className="flex flex-wrap items-center gap-6">
        <div className="flex items-center gap-3" role="group" aria-label="Passengers">
          <span className="text-small font-medium">Passengers</span>
          <Button
            variant="secondary"
            size="sm"
            aria-label="Fewer passengers"
            disabled={count <= 1}
            onClick={() => changeCount(count - 1)}
          >
            <Minus aria-hidden className="h-4 w-4" />
          </Button>
          <output aria-live="polite" className="w-6 text-center font-mono text-h3 tabular-nums">
            {count}
          </output>
          <Button
            variant="secondary"
            size="sm"
            aria-label="More passengers"
            disabled={count >= MAX_PAX}
            onClick={() => changeCount(count + 1)}
          >
            <Plus aria-hidden className="h-4 w-4" />
          </Button>
        </div>
        <label className="flex min-h-11 cursor-pointer items-center gap-2 text-small">
          <input
            type="checkbox"
            checked={auto}
            onChange={(e) => setAuto(e.target.checked)}
            className="h-4 w-4"
          />
          Auto-allocate for me
        </label>
      </Card>

      {coaches.isPending ? (
        <Skeleton className="h-64 w-full" aria-busy="true" />
      ) : coaches.isError ? (
        <ErrorState
          message={toApiError(coaches.error).message}
          onRetry={() => void coaches.refetch()}
        />
      ) : coachList.length === 0 ? (
        <EmptyState title="No coaches" description="This class has no coaches on this run." />
      ) : (
        <>
          <Tabs
            label="Coaches"
            value={String(activeCoach)}
            onChange={(id) => {
              setCoachId(Number(id));
              setSelected(new Set());
            }}
            tabs={coachList.map((c) => ({
              id: String(c.run_coach_id),
              label: `${c.coach_label} (${c.available_count})`,
              content: seatMap.isPending ? (
                <Skeleton className="h-64 w-full" aria-busy="true" />
              ) : seatMap.isError ? (
                <ErrorState
                  message={toApiError(seatMap.error).message}
                  onRetry={() => void seatMap.refetch()}
                />
              ) : (
                <SeatMap
                  coachLabel={seatMap.data.coach_label}
                  berths={berths}
                  selected={selected}
                  pulsing={pulsing}
                  onToggle={toggle}
                />
              ),
            }))}
          />
          <SeatLegend />
        </>
      )}

      <div className="sticky bottom-16 z-30 flex flex-wrap items-center justify-between gap-3 rounded-lg border border-border bg-surface p-3 md:bottom-4">
        <p role="status" className="text-small">
          {auto
            ? `We will pick ${count} ${count === 1 ? 'berth' : 'berths'} for you`
            : `${selected.size} of ${count} selected`}
        </p>
        <Button size="lg" loading={hold.isPending} disabled={!ready} onClick={onHold}>
          {auto ? 'Auto-allocate and hold' : 'Hold seats'}
        </Button>
      </div>

      <Dialog
        open={noSeats !== null}
        onClose={() => setNoSeats(null)}
        title="No confirmed berths left"
        description="There are not enough free berths for this group."
        footer={
          <>
            <Button variant="secondary" onClick={() => setNoSeats(null)}>
              Choose another class or date
            </Button>
            <ButtonLink
              to={`/book/waitlist?${new URLSearchParams({
                run: String(runId),
                from,
                to,
                class: cls,
                quota,
                pax: String(count),
              }).toString()}`}
            >
              Book RAC / waitlist
            </ButtonLink>
          </>
        }
      >
        {noSeats && (
          <p className="text-small">
            Current position: {noSeats.status === 'RAC' ? 'RAC' : 'Waitlist'} - RAC seats left:{' '}
            <strong>{noSeats.rac}</strong>, waitlist places left: <strong>{noSeats.wl}</strong>.
          </p>
        )}
      </Dialog>
    </div>
  );
}
