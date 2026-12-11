import { useQuery } from '@tanstack/react-query';
import { CalendarSearch, SlidersHorizontal } from 'lucide-react';
import { useMemo, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { catalogApi, type SearchResult } from '@/api/catalog';
import { toApiError } from '@/api/errors';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { Drawer } from '@/components/ui/Drawer';
import { EmptyState } from '@/components/ui/EmptyState';
import { ErrorState } from '@/components/ui/ErrorState';
import { Select } from '@/components/ui/Select';
import { Skeleton } from '@/components/ui/Skeleton';
import { addDays } from '@/lib/format';
import { applyFilters, countActive, EMPTY_FILTERS, sortResults, type SortKey } from './filters';
import { FiltersPanel } from './FiltersPanel';
import { SearchForm, searchUrl } from './SearchForm';
import { TrainCard } from './TrainCard';

const NO_ROWS: SearchResult[] = [];
const SORTS = [
  { value: 'departure', label: 'Departure' },
  { value: 'duration', label: 'Duration' },
  { value: 'fare', label: 'Fare' },
];

export function SearchPage() {
  const [params] = useSearchParams();
  const from = params.get('from') ?? '';
  const to = params.get('to') ?? '';
  const date = params.get('date') ?? '';
  const cls = params.get('class') ?? '';
  const quota = params.get('quota') ?? 'GN';
  const ready = Boolean(from && to && date);

  const [filters, setFilters] = useState(EMPTY_FILTERS);
  const [sort, setSort] = useState<SortKey>('departure');
  const [drawer, setDrawer] = useState(false);

  const query = useQuery({
    queryKey: ['search', from, to, date, cls, quota],
    queryFn: () => catalogApi.search({ from, to, date, class: cls || undefined, quota }),
    enabled: ready,
  });

  const rows = query.data ?? NO_ROWS;
  const shown = useMemo(
    () => sortResults(applyFilters(rows, filters), sort),
    [rows, filters, sort],
  );
  const classes = useMemo(
    () => [...new Set(rows.flatMap((r) => r.classes.map((c) => c.class_code)))].sort(),
    [rows],
  );
  const trainTypes = useMemo(() => [...new Set(rows.map((r) => r.train_type))].sort(), [rows]);
  const active = countActive(filters);

  const dayLink = (delta: number) => (
    <Link to={searchUrl({ from, to, date: addDays(date, delta), cls, quota })}>
      <Button variant="secondary">{delta < 0 ? 'Previous day' : 'Next day'}</Button>
    </Link>
  );

  return (
    <div className="flex flex-col gap-6 py-6">
      <h1 className="text-h1">Train search</h1>
      <Card>
        <SearchForm
          key={`${from}-${to}-${date}`}
          initial={{
            from: from ? { value: from, label: from } : null,
            to: to ? { value: to, label: to } : null,
            date,
            cls,
            quota,
          }}
        />
      </Card>

      {!ready ? (
        <EmptyState
          icon={CalendarSearch}
          title="Where are you headed?"
          description="Choose stations and a date to see trains."
        />
      ) : query.isPending ? (
        <div aria-busy="true" aria-label="Loading trains" className="flex flex-col gap-4">
          {[0, 1, 2].map((i) => (
            <Skeleton key={i} className="h-40 w-full" />
          ))}
        </div>
      ) : query.isError ? (
        <ErrorState
          message={toApiError(query.error).message}
          onRetry={() => void query.refetch()}
        />
      ) : (
        <div className="grid gap-6 lg:grid-cols-[16rem_1fr]">
          <aside aria-label="Filters" className="hidden lg:block">
            <FiltersPanel
              filters={filters}
              onChange={setFilters}
              classes={classes}
              trainTypes={trainTypes}
            />
          </aside>
          <section aria-label="Results" className="flex flex-col gap-4">
            <div className="flex flex-wrap items-end justify-between gap-3">
              <p role="status" className="text-small text-text-muted">
                {shown.length} of {rows.length} trains
              </p>
              <div className="flex items-end gap-2">
                <Button
                  variant="secondary"
                  className="lg:hidden"
                  onClick={() => setDrawer(true)}
                  aria-label={active ? `Filters (${active} active)` : 'Filters'}
                >
                  <SlidersHorizontal aria-hidden className="mr-2 h-4 w-4" />
                  Filters{active ? ` (${active})` : ''}
                </Button>
                <Select
                  label="Sort by"
                  options={SORTS}
                  value={sort}
                  onChange={(e) => setSort(e.target.value as SortKey)}
                />
              </div>
            </div>
            {shown.length === 0 ? (
              <EmptyState
                icon={CalendarSearch}
                title="No trains found"
                description={
                  active
                    ? 'No train matches your filters. Try clearing them.'
                    : 'No trains run on this date. Try the day before or after.'
                }
                action={
                  active ? (
                    <Button variant="secondary" onClick={() => setFilters(EMPTY_FILTERS)}>
                      Clear filters
                    </Button>
                  ) : (
                    <div className="flex gap-2">
                      {dayLink(-1)}
                      {dayLink(1)}
                    </div>
                  )
                }
              />
            ) : (
              shown.map((t) => <TrainCard key={t.run_id} train={t} quota={quota} />)
            )}
          </section>
        </div>
      )}

      <Drawer open={drawer} onClose={() => setDrawer(false)} title="Filters" side="bottom">
        <FiltersPanel
          filters={filters}
          onChange={setFilters}
          classes={classes}
          trainTypes={trainTypes}
        />
      </Drawer>
    </div>
  );
}
