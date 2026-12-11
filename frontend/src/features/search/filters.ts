import type { SearchResult } from '@/api/catalog';

export type TimeBucket = 'early' | 'morning' | 'afternoon' | 'evening';
export type SortKey = 'departure' | 'duration' | 'fare';

export interface Filters {
  buckets: TimeBucket[];
  classes: string[];
  trainTypes: string[];
  onlyAvailable: boolean;
}

export const EMPTY_FILTERS: Filters = {
  buckets: [],
  classes: [],
  trainTypes: [],
  onlyAvailable: false,
};

export const BUCKETS: { id: TimeBucket; label: string }[] = [
  { id: 'early', label: 'Before 6 AM' },
  { id: 'morning', label: '6 AM - 12 PM' },
  { id: 'afternoon', label: '12 PM - 6 PM' },
  { id: 'evening', label: 'After 6 PM' },
];

export function bucketOf(departure: string): TimeBucket {
  const h = Number(departure.slice(0, 2));
  if (h < 6) return 'early';
  if (h < 12) return 'morning';
  if (h < 18) return 'afternoon';
  return 'evening';
}

const minFare = (r: SearchResult): number =>
  Math.min(Infinity, ...r.classes.map((c) => (c.fare === null ? Infinity : Number(c.fare))));

/** Keep trains matching every active filter; the class filter also trims each train's class list. */
export function applyFilters(rows: SearchResult[], f: Filters): SearchResult[] {
  return rows
    .map((r) =>
      f.classes.length
        ? { ...r, classes: r.classes.filter((c) => f.classes.includes(c.class_code)) }
        : r,
    )
    .filter((r) => {
      if (f.buckets.length && !f.buckets.includes(bucketOf(r.from.departure))) return false;
      if (f.trainTypes.length && !f.trainTypes.includes(r.train_type)) return false;
      if (f.classes.length && r.classes.length === 0) return false;
      if (f.onlyAvailable && !r.classes.some((c) => c.availability.status === 'AVAILABLE')) {
        return false;
      }
      return true;
    });
}

export function sortResults(rows: SearchResult[], key: SortKey): SearchResult[] {
  const cmp: Record<SortKey, (a: SearchResult, b: SearchResult) => number> = {
    departure: (a, b) => a.from.departure.localeCompare(b.from.departure),
    duration: (a, b) => a.duration_minutes - b.duration_minutes,
    fare: (a, b) => minFare(a) - minFare(b),
  };
  return [...rows].sort(cmp[key]);
}

export function toggle<T>(list: T[], item: T): T[] {
  return list.includes(item) ? list.filter((x) => x !== item) : [...list, item];
}

export function countActive(f: Filters): number {
  return f.buckets.length + f.classes.length + f.trainTypes.length + (f.onlyAvailable ? 1 : 0);
}
