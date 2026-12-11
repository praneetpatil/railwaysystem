import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { adminApi, type RunAdmin } from '@/api/admin';
import { toApiError } from '@/api/errors';
import { Badge, type BadgeVariant } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { DatePicker } from '@/components/ui/DatePicker';
import { ErrorState } from '@/components/ui/ErrorState';
import { Select } from '@/components/ui/Select';
import { Skeleton } from '@/components/ui/Skeleton';
import { Table, type Column } from '@/components/ui/Table';
import { notify } from '@/components/ui/Toast';
import { useAuth } from '@/features/auth/useAuth';
import { useSearchParams } from 'react-router-dom';

const STATUS_VARIANT: Record<string, BadgeVariant> = {
  OPEN: 'CNF',
  SCHEDULED: 'info',
  CHARTED: 'RAC',
  DEPARTED: 'neutral',
  CANCELLED: 'CAN',
};

const STATUSES = [
  { value: '', label: 'All statuses' },
  { value: 'SCHEDULED', label: 'Scheduled' },
  { value: 'OPEN', label: 'Open' },
  { value: 'CHARTED', label: 'Charted' },
  { value: 'DEPARTED', label: 'Departed' },
  { value: 'CANCELLED', label: 'Cancelled' },
];

export function RunsPage() {
  const [params, setParams] = useSearchParams();
  const status = params.get('status') ?? '';
  const date = params.get('date') ?? '';
  const { hasRole } = useAuth();
  const isAdmin = hasRole('ADMIN');
  const qc = useQueryClient();

  const runs = useQuery({
    queryKey: ['admin-runs', status, date],
    queryFn: () => adminApi.runs({ ...(status ? { status } : {}), ...(date ? { date } : {}) }),
  });

  const open = useMutation({
    mutationFn: (id: number) => adminApi.openRun(id),
    onSuccess: async (run) => {
      notify.success(`Run ${run.run_id} is open for booking`);
      await qc.invalidateQueries({ queryKey: ['admin-runs'] });
    },
    onError: (err) => notify.error(toApiError(err).message),
  });

  const setFilter = (key: 'status' | 'date', value: string) => {
    const next = new URLSearchParams(params);
    if (value) next.set(key, value);
    else next.delete(key);
    setParams(next);
  };

  const columns: Column<RunAdmin>[] = [
    { key: 'run_id', header: 'Run', sortValue: (r) => r.run_id },
    {
      key: 'train',
      header: 'Train',
      sortValue: (r) => r.train_name,
      cell: (r) => (
        <span>
          {r.train_name} <span className="font-mono text-text-muted">{r.train_no}</span>
        </span>
      ),
    },
    { key: 'journey_date', header: 'Date', sortValue: (r) => r.journey_date },
    {
      key: 'run_status',
      header: 'Status',
      sortValue: (r) => r.run_status ?? '',
      cell: (r) => (
        <Badge variant={STATUS_VARIANT[r.run_status ?? ''] ?? 'neutral'}>{r.run_status}</Badge>
      ),
    },
    {
      key: 'actions',
      header: 'Actions',
      cell: (r) => (
        <div className="flex gap-2">
          <Link
            to={`/admin/runs/${r.run_id}?train=${r.train_no}`}
            aria-label={`Seats of run ${r.run_id}`}
            className="inline-flex min-h-9 items-center rounded-md border border-border px-3 text-small hover:bg-primary-soft"
          >
            Seats
          </Link>
          {isAdmin && r.run_status === 'SCHEDULED' && (
            <Button
              size="sm"
              aria-label={`Open run ${r.run_id}`}
              loading={open.isPending && open.variables === r.run_id}
              onClick={() => open.mutate(r.run_id)}
            >
              Open run
            </Button>
          )}
        </div>
      ),
    },
  ];

  return (
    <div className="flex flex-col gap-4">
      <h1 className="text-h1">Runs &amp; Seats</h1>
      <div className="flex flex-wrap items-end gap-3">
        <Select
          label="Status"
          options={STATUSES}
          value={status}
          onChange={(e) => setFilter('status', e.target.value)}
        />
        <DatePicker
          label="Journey date"
          maxDaysAhead={120}
          value={date}
          onChange={(e) => setFilter('date', e.target.value)}
        />
      </div>
      {runs.isPending ? (
        <Skeleton aria-busy="true" className="h-64 w-full" />
      ) : runs.isError ? (
        <ErrorState message={toApiError(runs.error).message} onRetry={() => void runs.refetch()} />
      ) : (
        <div className="max-h-[32rem] overflow-auto rounded-lg border border-border">
          <Table
            caption="Train runs"
            columns={columns}
            rows={runs.data}
            rowKey={(r) => r.run_id}
            emptyText="No runs match these filters."
          />
        </div>
      )}
    </div>
  );
}
