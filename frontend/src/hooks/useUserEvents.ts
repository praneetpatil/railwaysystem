import { useEffect, useRef } from 'react';
import { tokenStore } from '@/api/tokens';
import { backoffDelay, PING_MS } from '@/features/seatmap/useSeatSocket';

export type UserEventName =
  | 'BOOKING_CONFIRMED'
  | 'HOLD_EXPIRED'
  | 'WAITLIST_PROMOTED'
  | 'PAYMENT_FAILED'
  | 'PAYMENT_REFUNDED'
  | 'BOOKING_CANCELLED';

export interface UserEvent {
  type: 'user.event';
  event: UserEventName;
  payload: Record<string, unknown>;
  version: number;
}

/**
 * Personal events from ``/ws/me/`` (booking confirmed, payment failed, waitlist promoted ...).
 * Pings every 25 s and reconnects with the same back-off as the seat map socket.
 */
export function useUserEvents(onEvent: (e: UserEvent) => void, enabled = true): void {
  const handler = useRef(onEvent);
  handler.current = onEvent;

  useEffect(() => {
    const token = tokenStore.getAccess();
    if (!enabled || !token) return;
    let ws: WebSocket | null = null;
    let closedByUs = false;
    let attempt = 0;
    let pingTimer: number | undefined;
    let retryTimer: number | undefined;

    const connect = () => {
      const scheme = window.location.protocol === 'https:' ? 'wss' : 'ws';
      ws = new WebSocket(`${scheme}://${window.location.host}/ws/me/?token=${token}`);
      ws.onopen = () => {
        attempt = 0;
        window.clearInterval(pingTimer);
        pingTimer = window.setInterval(() => {
          if (ws?.readyState === WebSocket.OPEN) ws.send(JSON.stringify({ type: 'ping' }));
        }, PING_MS);
      };
      ws.onmessage = (ev: MessageEvent<string>) => {
        try {
          const msg = JSON.parse(ev.data) as { type: string };
          if (msg.type === 'user.event') handler.current(msg as UserEvent);
        } catch {
          /* ignore malformed frames */
        }
      };
      ws.onclose = (ev: CloseEvent) => {
        window.clearInterval(pingTimer);
        if (closedByUs || ev.code === 4401) return; // 4401: token rejected, do not hammer
        retryTimer = window.setTimeout(connect, backoffDelay(attempt));
        attempt += 1;
      };
      ws.onerror = () => ws?.close();
    };

    connect();
    return () => {
      closedByUs = true;
      window.clearInterval(pingTimer);
      window.clearTimeout(retryTimer);
      ws?.close();
    };
  }, [enabled]);
}
