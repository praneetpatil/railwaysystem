import { useQueryClient } from '@tanstack/react-query';
import { useEffect, useRef, useState } from 'react';
import type { SeatMapData } from '@/api/catalog';
import { tokenStore } from '@/api/tokens';
import type { LiveStatus } from '@/components/ui/LiveDot';
import { flattenUpdates, fromSnapshot, mergeSeatUpdates, type SocketMessage } from './seatState';

export const PING_MS = 25_000;
const MAX_BACKOFF_MS = 15_000;
/** Close codes that mean "do not retry" (bad request / not found from the server). */
const FATAL_CODES = new Set([4400, 4404]);

export function seatMapKey(runId: number, coachId: number, from: string, to: string) {
  return ['seatmap', runId, coachId, from, to] as const;
}

export function backoffDelay(attempt: number): number {
  return Math.min(1000 * 2 ** attempt, MAX_BACKOFF_MS);
}

export function socketUrl(runId: number, coachId: number, from: string, to: string): string {
  const scheme = window.location.protocol === 'https:' ? 'wss' : 'ws';
  const q = new URLSearchParams({ from, to });
  const token = tokenStore.getAccess();
  if (token) q.set('token', token);
  return `${scheme}://${window.location.host}/ws/runs/${runId}/coaches/${coachId}/?${q.toString()}`;
}

export interface UseSeatSocketOptions {
  runId: number;
  coachId: number | null;
  from: string;
  to: string;
  /** Seats whose state just changed through a live update (for the pulse animation). */
  onChanged?: (seatIds: number[]) => void;
}

/**
 * Live seat map of one coach: connects to ``/ws/runs/<run>/coaches/<coach>/``, pings every 25 s,
 * reconnects with 1, 2, 4 ... 15 s back-off and merges ``seat.update`` / ``seat.batch`` /
 * ``snapshot`` messages into the TanStack Query cache (``seatMapKey``), ignoring older versions.
 * After a reconnect the snapshot is refetched so nothing missed in the gap is lost.
 */
export function useSeatSocket({ runId, coachId, from, to, onChanged }: UseSeatSocketOptions): {
  status: LiveStatus;
} {
  const qc = useQueryClient();
  const [status, setStatus] = useState<LiveStatus>('reconnecting');
  const onChangedRef = useRef(onChanged);
  onChangedRef.current = onChanged;

  useEffect(() => {
    if (coachId === null) return;
    const key = seatMapKey(runId, coachId, from, to);
    let ws: WebSocket | null = null;
    let closedByUs = false;
    let attempt = 0;
    let opened = false;
    let pingTimer: number | undefined;
    let retryTimer: number | undefined;

    const stopPing = () => window.clearInterval(pingTimer);

    const handle = (msg: SocketMessage) => {
      if (msg.type === 'snapshot') {
        qc.setQueryData<SeatMapData>(key, (old) => {
          const fresh = fromSnapshot(msg);
          // keep berths I am optimistically holding until the server says otherwise
          if (!old) return fresh;
          const mine = new Map(old.berths.filter((b) => b.is_mine).map((b) => [b.seat_id, b]));
          return {
            ...fresh,
            berths: fresh.berths.map((b) =>
              !b.is_mine && mine.has(b.seat_id) && b.status === 'AVAILABLE'
                ? { ...b, status: 'HELD', is_mine: true }
                : b,
            ),
          };
        });
        return;
      }
      if (msg.type === 'seat.update' || msg.type === 'seat.batch') {
        let refetch = false;
        qc.setQueryData<SeatMapData>(key, (old) => {
          if (!old) return old;
          const r = mergeSeatUpdates(
            old,
            flattenUpdates(msg),
            old.from_seq ?? 0,
            old.to_seq ?? Number.MAX_SAFE_INTEGER,
          );
          refetch = r.needsRefetch;
          if (r.changed.length) onChangedRef.current?.(r.changed);
          return r.map;
        });
        if (refetch) void qc.invalidateQueries({ queryKey: key });
      }
    };

    const connect = () => {
      ws = new WebSocket(socketUrl(runId, coachId, from, to));
      ws.onopen = () => {
        setStatus('connected');
        if (opened) void qc.invalidateQueries({ queryKey: key }); // reconnect: refetch the snapshot
        opened = true;
        attempt = 0;
        stopPing();
        pingTimer = window.setInterval(() => {
          if (ws?.readyState === WebSocket.OPEN) ws.send(JSON.stringify({ type: 'ping' }));
        }, PING_MS);
      };
      ws.onmessage = (ev: MessageEvent<string>) => {
        try {
          handle(JSON.parse(ev.data) as SocketMessage);
        } catch {
          /* ignore malformed frames */
        }
      };
      ws.onclose = (ev: CloseEvent) => {
        stopPing();
        if (closedByUs) return;
        if (FATAL_CODES.has(ev.code)) {
          setStatus('offline');
          return;
        }
        setStatus('reconnecting');
        retryTimer = window.setTimeout(connect, backoffDelay(attempt));
        attempt += 1;
      };
      ws.onerror = () => ws?.close();
    };

    connect();
    return () => {
      closedByUs = true;
      stopPing();
      window.clearTimeout(retryTimer);
      ws?.close();
    };
  }, [qc, runId, coachId, from, to]);

  return { status };
}
