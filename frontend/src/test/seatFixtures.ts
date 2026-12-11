import type { Berth, SeatMapData } from '@/api/catalog';

export function berth(id: number, overrides: Partial<Berth> = {}): Berth {
  return {
    seat_id: id,
    berth_no: id,
    berth_type: 'LB',
    compartment_no: Math.ceil(id / 8),
    quota_code: 'GN',
    status: 'AVAILABLE',
    hold_expires_at: null,
    is_mine: false,
    ...overrides,
  };
}

export function seatMap(overrides: Partial<SeatMapData> = {}): SeatMapData {
  return {
    run_id: 7,
    run_coach_id: 70,
    coach_label: 'S1',
    class_code: 'SL',
    from: 'SBC',
    to: 'UBL',
    from_seq: 1,
    to_seq: 4,
    berths: [1, 2, 3, 4].map((i) => berth(i)),
    ...overrides,
  };
}

let ts = 1000;
export function update(
  seatId: number,
  status: 'AVAILABLE' | 'HELD' | 'BOOKED' | 'BLOCKED',
  extra: { from_seq?: number; to_seq?: number; version?: number } = {},
) {
  ts += 1;
  return {
    type: 'seat.update' as const,
    seat_id: seatId,
    from_seq: extra.from_seq ?? 1,
    to_seq: extra.to_seq ?? 4,
    status,
    hold_expires_at: status === 'HELD' ? '2026-12-01T10:15:00Z' : null,
    version: extra.version ?? ts,
  };
}

/** Minimal WebSocket stand-in that tests drive by hand. */
export class FakeWebSocket {
  static OPEN = 1;
  static CLOSED = 3;
  static instances: FakeWebSocket[] = [];
  readyState = 0;
  sent: string[] = [];
  onopen: (() => void) | null = null;
  onmessage: ((ev: MessageEvent<string>) => void) | null = null;
  onclose: ((ev: CloseEvent) => void) | null = null;
  onerror: (() => void) | null = null;

  constructor(public url: string) {
    FakeWebSocket.instances.push(this);
  }
  send(data: string) {
    this.sent.push(data);
  }
  close() {
    this.readyState = 3;
  }
  open() {
    this.readyState = 1;
    this.onopen?.();
  }
  emit(msg: unknown) {
    this.onmessage?.({ data: JSON.stringify(msg) } as MessageEvent<string>);
  }
  drop(code = 1006) {
    this.readyState = 3;
    this.onclose?.({ code } as CloseEvent);
  }
  static reset() {
    FakeWebSocket.instances = [];
  }
  static get last(): FakeWebSocket {
    return FakeWebSocket.instances[FakeWebSocket.instances.length - 1] as FakeWebSocket;
  }
}
