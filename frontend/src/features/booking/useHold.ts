import { useQuery } from '@tanstack/react-query';
import { useEffect, useRef } from 'react';
import { bookingApi } from '@/api/booking';

export const holdKey = (holdId: number) => ['hold', holdId] as const;

/**
 * The hold plus a deadline that does not depend on the device clock: the server sends
 * ``seconds_left`` and we count from the moment the answer arrived.
 */
export function useHold(holdId: number) {
  const query = useQuery({
    queryKey: holdKey(holdId),
    queryFn: () => bookingApi.getHold(holdId),
    enabled: Number.isFinite(holdId),
    staleTime: 30_000,
    refetchOnWindowFocus: false,
  });
  const deadline = query.data ? query.dataUpdatedAt + query.data.seconds_left * 1000 : null;
  return { ...query, deadline };
}

/** Warn on tab close / reload while a hold is open (the hold itself expires on its own). */
export function useLeaveWarning(active: boolean): void {
  const on = useRef(active);
  on.current = active;
  useEffect(() => {
    const onBeforeUnload = (e: BeforeUnloadEvent) => {
      if (!on.current) return;
      e.preventDefault();
    };
    window.addEventListener('beforeunload', onBeforeUnload);
    return () => window.removeEventListener('beforeunload', onBeforeUnload);
  }, []);
}
