import { safeGetJson, safeSet } from '@/lib/storage';

export interface RecentSearch {
  from: string;
  fromName: string;
  to: string;
  toName: string;
}

const KEY = 'railseat.recent';
const MAX = 5;

export function loadRecent(): RecentSearch[] {
  const parsed = safeGetJson<unknown>(KEY, []);
  return Array.isArray(parsed) ? (parsed as RecentSearch[]).slice(0, MAX) : [];
}

export function saveRecent(item: RecentSearch): RecentSearch[] {
  const next = [
    item,
    ...loadRecent().filter((r) => !(r.from === item.from && r.to === item.to)),
  ].slice(0, MAX);
  safeSet(KEY, JSON.stringify(next));
  return next;
}
