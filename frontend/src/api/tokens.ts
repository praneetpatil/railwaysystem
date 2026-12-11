import { safeGet, safeRemove, safeSet } from '@/lib/storage';

const REFRESH_KEY = 'railseat.refresh';
let accessToken: string | null = null; // memory only: never written to storage

export const tokenStore = {
  getAccess: (): string | null => accessToken,
  getRefresh: (): string | null => safeGet(REFRESH_KEY),
  set(access: string, refresh?: string | null): void {
    accessToken = access;
    if (refresh) safeSet(REFRESH_KEY, refresh);
  },
  clear(): void {
    accessToken = null;
    safeRemove(REFRESH_KEY);
  },
};
