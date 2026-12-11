import { ArrowDown, ArrowUp, ChevronsUpDown } from 'lucide-react';
import { useMemo, useState, type ReactNode } from 'react';
import { cn } from '@/lib/cn';

export interface Column<T> {
  key: string;
  header: string;
  /** Cell content; defaults to ``String(row[key])``. */
  cell?: (row: T) => ReactNode;
  /** Makes the column sortable; returns the value to compare. */
  sortValue?: (row: T) => string | number;
  align?: 'left' | 'right';
}

export interface TableProps<T> {
  columns: Column<T>[];
  rows: T[];
  rowKey: (row: T) => string | number;
  caption?: string;
  emptyText?: string;
  className?: string;
}

type Sort = { key: string; dir: 'asc' | 'desc' } | null;

/** Sortable table with a sticky header (wrap it in a scrolling container with a max height). */
export function Table<T>({
  columns,
  rows,
  rowKey,
  caption,
  emptyText = 'No rows',
  className,
}: TableProps<T>) {
  const [sort, setSort] = useState<Sort>(null);

  const sorted = useMemo(() => {
    const col = columns.find((c) => c.key === sort?.key);
    if (!sort || !col?.sortValue) return rows;
    const value = col.sortValue;
    const factor = sort.dir === 'asc' ? 1 : -1;
    return [...rows].sort((a, b) => {
      const x = value(a);
      const y = value(b);
      return (x < y ? -1 : x > y ? 1 : 0) * factor;
    });
  }, [rows, columns, sort]);

  const toggle = (key: string) =>
    setSort((s) =>
      s?.key === key ? (s.dir === 'asc' ? { key, dir: 'desc' } : null) : { key, dir: 'asc' },
    );

  return (
    <div className={cn('overflow-auto rounded-lg border border-border', className)}>
      <table className="w-full border-collapse text-small">
        {caption && <caption className="sr-only">{caption}</caption>}
        <thead className="sticky top-0 bg-primary-soft text-left text-text">
          <tr>
            {columns.map((c) => {
              const active = sort?.key === c.key;
              return (
                <th
                  key={c.key}
                  scope="col"
                  aria-sort={
                    active
                      ? sort.dir === 'asc'
                        ? 'ascending'
                        : 'descending'
                      : c.sortValue
                        ? 'none'
                        : undefined
                  }
                  className={cn('px-3 py-2 font-semibold', c.align === 'right' && 'text-right')}
                >
                  {c.sortValue ? (
                    <button
                      type="button"
                      onClick={() => toggle(c.key)}
                      className="inline-flex min-h-8 items-center gap-1"
                    >
                      {c.header}
                      {active ? (
                        sort.dir === 'asc' ? (
                          <ArrowUp aria-hidden className="h-3.5 w-3.5" />
                        ) : (
                          <ArrowDown aria-hidden className="h-3.5 w-3.5" />
                        )
                      ) : (
                        <ChevronsUpDown aria-hidden className="h-3.5 w-3.5 text-text-muted" />
                      )}
                    </button>
                  ) : (
                    c.header
                  )}
                </th>
              );
            })}
          </tr>
        </thead>
        <tbody>
          {sorted.length === 0 ? (
            <tr>
              <td colSpan={columns.length} className="px-3 py-8 text-center text-text-muted">
                {emptyText}
              </td>
            </tr>
          ) : (
            sorted.map((row) => (
              <tr key={rowKey(row)} className="border-t border-border">
                {columns.map((c) => (
                  <td
                    key={c.key}
                    className={cn('px-3 py-2', c.align === 'right' && 'text-right tabular-nums')}
                  >
                    {c.cell ? c.cell(row) : String((row as Record<string, unknown>)[c.key] ?? '')}
                  </td>
                ))}
              </tr>
            ))
          )}
        </tbody>
      </table>
    </div>
  );
}
