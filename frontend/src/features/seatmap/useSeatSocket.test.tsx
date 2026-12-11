import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act, renderHook } from '@testing-library/react';
import type { ReactNode } from 'react';
import { afterEach, beforeEach, vi } from 'vitest';
import { tokenStore } from '@/api/tokens';
import { FakeWebSocket, seatMap, update } from '@/test/seatFixtures';
import { backoffDelay, PING_MS, seatMapKey, socketUrl, useSeatSocket } from './useSeatSocket';

const key = seatMapKey(7, 70, 'SBC', 'UBL');

function setup() {
  const qc = new QueryClient();
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={qc}>{children}</QueryClientProvider>
  );
  const onChanged = vi.fn();
  const hook = renderHook(
    () => useSeatSocket({ runId: 7, coachId: 70, from: 'SBC', to: 'UBL', onChanged }),
    { wrapper },
  );
  return { qc, onChanged, ...hook };
}

beforeEach(() => {
  vi.useFakeTimers();
  FakeWebSocket.reset();
  vi.stubGlobal('WebSocket', FakeWebSocket);
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe('useSeatSocket', () => {
  it('connects to the coach URL with the token and shows Live once open', () => {
    tokenStore.set('abc', null);
    const { result } = setup();
    expect(FakeWebSocket.last.url).toMatch(
      /^ws:\/\/[^/]+\/ws\/runs\/7\/coaches\/70\/\?from=SBC&to=UBL&token=abc$/,
    );
    expect(result.current.status).toBe('reconnecting');
    act(() => FakeWebSocket.last.open());
    expect(result.current.status).toBe('connected');
  });

  it('merges seat.update and seat.batch into the query cache and reports changes', () => {
    const { qc, onChanged } = setup();
    qc.setQueryData(key, seatMap());
    act(() => FakeWebSocket.last.open());
    act(() => FakeWebSocket.last.emit(update(1, 'HELD')));
    expect(qc.getQueryData<ReturnType<typeof seatMap>>(key)?.berths[0]?.status).toBe('HELD');
    expect(onChanged).toHaveBeenLastCalledWith([1]);

    act(() =>
      FakeWebSocket.last.emit({
        type: 'seat.batch',
        version: 99999,
        updates: [update(2, 'BOOKED', { version: 99999 }), update(3, 'HELD', { version: 99999 })],
      }),
    );
    const berths = qc.getQueryData<ReturnType<typeof seatMap>>(key)?.berths;
    expect(berths?.map((b) => b.status)).toEqual(['HELD', 'BOOKED', 'HELD', 'AVAILABLE']);
  });

  it('ignores a stale update after a newer snapshot', () => {
    const { qc } = setup();
    act(() => FakeWebSocket.last.open());
    act(() => FakeWebSocket.last.emit({ type: 'snapshot', version: 5000, data: seatMap() }));
    act(() => FakeWebSocket.last.emit(update(1, 'BOOKED', { version: 4000 })));
    expect(qc.getQueryData<ReturnType<typeof seatMap>>(key)?.berths[0]?.status).toBe('AVAILABLE');
    act(() => FakeWebSocket.last.emit(update(1, 'BOOKED', { version: 5001 })));
    expect(qc.getQueryData<ReturnType<typeof seatMap>>(key)?.berths[0]?.status).toBe('BOOKED');
  });

  it('pings every 25 seconds', () => {
    setup();
    act(() => FakeWebSocket.last.open());
    act(() => {
      vi.advanceTimersByTime(PING_MS * 2 + 10);
    });
    expect(FakeWebSocket.last.sent).toEqual([
      JSON.stringify({ type: 'ping' }),
      JSON.stringify({ type: 'ping' }),
    ]);
  });

  it('reconnects with exponential back-off and refetches the snapshot afterwards', () => {
    const { qc, result } = setup();
    const invalidate = vi.spyOn(qc, 'invalidateQueries');
    act(() => FakeWebSocket.last.open());
    expect(invalidate).not.toHaveBeenCalled(); // first connect: the server sends a snapshot

    act(() => FakeWebSocket.last.drop());
    expect(result.current.status).toBe('reconnecting');
    expect(FakeWebSocket.instances).toHaveLength(1);
    act(() => {
      vi.advanceTimersByTime(999);
    });
    expect(FakeWebSocket.instances).toHaveLength(1);
    act(() => {
      vi.advanceTimersByTime(1);
    });
    expect(FakeWebSocket.instances).toHaveLength(2);

    // second failure waits 2 s
    act(() => FakeWebSocket.last.drop());
    act(() => {
      vi.advanceTimersByTime(1999);
    });
    expect(FakeWebSocket.instances).toHaveLength(2);
    act(() => {
      vi.advanceTimersByTime(1);
    });
    expect(FakeWebSocket.instances).toHaveLength(3);

    act(() => FakeWebSocket.last.open());
    expect(result.current.status).toBe('connected');
    expect(invalidate).toHaveBeenCalledWith({ queryKey: key });
  });

  it('stops retrying on a fatal close code and shows Offline', () => {
    const { result } = setup();
    act(() => FakeWebSocket.last.drop(4404));
    expect(result.current.status).toBe('offline');
    act(() => {
      vi.advanceTimersByTime(60_000);
    });
    expect(FakeWebSocket.instances).toHaveLength(1);
  });

  it('closes the socket on unmount and does not reconnect', () => {
    const { unmount } = setup();
    const ws = FakeWebSocket.last;
    unmount();
    expect(ws.readyState).toBe(3);
    act(() => {
      vi.advanceTimersByTime(60_000);
    });
    expect(FakeWebSocket.instances).toHaveLength(1);
  });
});

describe('helpers', () => {
  it('backs off 1, 2, 4, 8, 15, 15 seconds', () => {
    expect([0, 1, 2, 3, 4, 5].map(backoffDelay)).toEqual([1000, 2000, 4000, 8000, 15000, 15000]);
  });
  it('omits the token when signed out', () => {
    tokenStore.clear();
    expect(socketUrl(1, 2, 'A', 'B')).not.toContain('token=');
  });
});
