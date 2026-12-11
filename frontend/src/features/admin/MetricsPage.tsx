import { useQuery } from '@tanstack/react-query';
import { Activity, Clock, Lock, ShieldAlert, Zap } from 'lucide-react';
import { useMemo } from 'react';
import {
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { adminApi, type Snapshot } from '@/api/admin';
import { toApiError } from '@/api/errors';
import { Badge } from '@/components/ui/Badge';
import { Card } from '@/components/ui/Card';
import { ErrorState } from '@/components/ui/ErrorState';
import { LiveDot } from '@/components/ui/LiveDot';
import { Skeleton } from '@/components/ui/Skeleton';
import { StatCard } from '@/components/ui/StatCard';

export const POLL_MS = 5000;

interface Point {
  time: string;
  tps: number;
  p50: number;
  p95: number;
  p99: number;
  commits: number;
  aborts: number;
}

export function toPoints(rows: Snapshot[]): Point[] {
  return rows.map((s) => ({
    time: new Date(s.captured_at).toLocaleTimeString([], {
      hour: '2-digit',
      minute: '2-digit',
      second: '2-digit',
    }),
    tps: Number(s.throughput_tps),
    p50: Number(s.latency_p50_ms ?? 0),
    p95: Number(s.latency_p95_ms ?? 0),
    p99: Number(s.latency_p99_ms ?? 0),
    commits: s.commits ?? 0,
    aborts: s.aborts ?? 0,
  }));
}

// Block C tokens, so the lines follow light / dark mode.
const C = {
  primary: 'rgb(var(--primary))',
  success: 'rgb(var(--success))',
  warning: 'rgb(var(--warning))',
  danger: 'rgb(var(--danger))',
  info: 'rgb(var(--info))',
  grid: 'rgb(var(--border))',
  text: 'rgb(var(--text-muted))',
};

function Chart({
  title,
  data,
  lines,
}: {
  title: string;
  data: Point[];
  lines: { key: keyof Point; name: string; color: string }[];
}) {
  return (
    <Card className="flex flex-col gap-2">
      <h2 className="text-h3 font-semibold">{title}</h2>
      <div role="img" aria-label={`${title} over time`} className="h-56 w-full">
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={data} margin={{ top: 8, right: 8, bottom: 0, left: 0 }}>
            <CartesianGrid stroke={C.grid} strokeDasharray="3 3" />
            <XAxis dataKey="time" stroke={C.text} tick={{ fontSize: 11 }} minTickGap={32} />
            <YAxis stroke={C.text} tick={{ fontSize: 11 }} width={40} />
            <Tooltip />
            <Legend />
            {lines.map((l) => (
              <Line
                key={l.key}
                type="monotone"
                dataKey={l.key}
                name={l.name}
                stroke={l.color}
                strokeWidth={2}
                dot={false}
                isAnimationActive={false}
              />
            ))}
          </LineChart>
        </ResponsiveContainer>
      </div>
    </Card>
  );
}

/** Live numbers and charts; polls the server every 5 seconds. */
export function MetricsPage() {
  const summary = useQuery({
    queryKey: ['monitoring-summary'],
    queryFn: () => adminApi.summary(),
    refetchInterval: POLL_MS,
  });
  const snaps = useQuery({
    queryKey: ['monitoring-snapshots'],
    queryFn: () => adminApi.snapshots(),
    refetchInterval: POLL_MS,
  });
  const points = useMemo(() => toPoints(snaps.data ?? []), [snaps.data]);

  if (summary.isPending) return <Skeleton aria-busy="true" className="h-64 w-full" />;
  if (summary.isError) {
    return (
      <ErrorState
        message={toApiError(summary.error).message}
        onRetry={() => void summary.refetch()}
      />
    );
  }
  const s = summary.data;
  const perMinute = s.window_minutes ? s.deadlocks / s.window_minutes : 0;
  const abortPct = s.abort_rate * 100;

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-h1">Live metrics</h1>
          <p className="text-small text-text-muted">
            Strategy <Badge variant="info">{s.strategy}</Badge> at{' '}
            <Badge variant="neutral">{s.isolation}</Badge> · last {s.window_minutes} min
          </p>
        </div>
        <LiveDot status="connected" />
      </div>

      <section aria-label="Key numbers" className="grid grid-cols-2 gap-3 lg:grid-cols-5">
        <StatCard
          label="Throughput"
          value={s.throughput_tps.toFixed(1)}
          hint="transactions / s"
          icon={Zap}
        />
        <StatCard
          label="p95 latency"
          value={s.latency_p95_ms == null ? '-' : `${Math.round(s.latency_p95_ms)} ms`}
          icon={Clock}
        />
        <StatCard
          label="Abort rate"
          value={`${abortPct.toFixed(1)}%`}
          hint={`${s.aborts} of ${s.commits + s.aborts}`}
          icon={Activity}
          tone={abortPct > 20 ? 'danger' : abortPct > 5 ? 'warning' : 'default'}
        />
        <StatCard label="Active holds" value={s.active_holds} icon={Lock} />
        <StatCard
          label="Deadlocks / min"
          value={perMinute.toFixed(2)}
          hint={`${s.deadlocks} in window`}
          icon={ShieldAlert}
          tone={s.deadlocks > 0 ? 'warning' : 'success'}
        />
      </section>

      {snaps.isError ? (
        <ErrorState title="Charts unavailable" message={toApiError(snaps.error).message} />
      ) : points.length === 0 ? (
        <Card className="text-small text-text-muted">
          No metric snapshots yet. They appear a few seconds after the first bookings.
        </Card>
      ) : (
        <div className="grid gap-4 lg:grid-cols-2">
          <Chart
            title="Throughput (TPS)"
            data={points}
            lines={[{ key: 'tps', name: 'TPS', color: C.primary }]}
          />
          <Chart
            title="Latency (ms)"
            data={points}
            lines={[
              { key: 'p50', name: 'p50', color: C.success },
              { key: 'p95', name: 'p95', color: C.warning },
              { key: 'p99', name: 'p99', color: C.danger },
            ]}
          />
          <Chart
            title="Commits and aborts"
            data={points}
            lines={[
              { key: 'commits', name: 'Commits', color: C.info },
              { key: 'aborts', name: 'Aborts', color: C.danger },
            ]}
          />
        </div>
      )}
    </div>
  );
}
