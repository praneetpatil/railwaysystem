import type { Berth, BerthStatus, SeatMapData } from '@/api/catalog';

/** ``seat.update`` message from the server (segments ``[from_seq, to_seq)`` changed). */
export interface SeatUpdate {
  type: 'seat.update';
  seat_id: number;
  from_seq: number;
  to_seq: number;
  status: BerthStatus;
  hold_expires_at: string | null;
  version: number;
}

export interface SeatBatch {
  type: 'seat.batch';
  updates: SeatUpdate[];
  version: number;
}

export interface Snapshot {
  type: 'snapshot';
  version: number;
  data: SeatMapData;
}

export type SocketMessage =
  | SeatUpdate
  | SeatBatch
  | Snapshot
  | { type: 'pong'; ts: string }
  | { type: 'error'; code: string; message: string };

/** Higher wins when several segments of a journey differ (same order as the server's SQL). */
const RANK: Record<BerthStatus, number> = { AVAILABLE: 0, BLOCKED: 1, HELD: 2, BOOKED: 3 };

export interface MergeResult {
  map: SeatMapData;
  /** Seats whose displayed state changed (for the pulse animation). */
  changed: number[];
  /** A partial release cannot be folded in safely: ask for a fresh snapshot. */
  needsRefetch: boolean;
}

/**
 * Fold seat updates into a seat map.
 *
 * - An update is ignored when its ``version`` is not newer than the berth's last applied version.
 * - Updates that do not overlap the journey ``[from_seq, to_seq)`` do not change the berth.
 * - A non-available status raises the berth to that status (never lowers it).
 * - ``AVAILABLE`` frees the berth only when the update covers the whole journey; otherwise the
 *   other segments may still be taken, so the caller should refetch.
 */
export function mergeSeatUpdates(
  map: SeatMapData,
  updates: SeatUpdate[],
  fromSeq: number,
  toSeq: number,
): MergeResult {
  const byId = new Map(map.berths.map((b) => [b.seat_id, b]));
  const next = new Map<number, Berth>();
  const changed = new Set<number>();
  let needsRefetch = false;

  for (const u of updates) {
    const current = next.get(u.seat_id) ?? byId.get(u.seat_id);
    if (!current) continue;
    if (current.version !== undefined && u.version <= current.version) continue;
    if (u.to_seq <= fromSeq || u.from_seq >= toSeq) {
      next.set(u.seat_id, { ...current, version: u.version });
      continue;
    }
    let updated: Berth = { ...current, version: u.version };
    if (u.status === 'AVAILABLE') {
      if (u.from_seq <= fromSeq && u.to_seq >= toSeq) {
        updated = { ...updated, status: 'AVAILABLE', hold_expires_at: null, is_mine: false };
      } else if (current.status !== 'AVAILABLE') {
        needsRefetch = true;
      }
    } else if (RANK[u.status] >= RANK[current.status]) {
      updated = {
        ...updated,
        status: u.status,
        hold_expires_at: u.status === 'HELD' ? u.hold_expires_at : null,
        // someone else's hold never makes the berth mine; our own optimistic hold stays ours
        is_mine: u.status === 'HELD' && current.status === 'HELD' ? current.is_mine : false,
      };
    }
    if (updated.status !== current.status || updated.is_mine !== current.is_mine) {
      changed.add(u.seat_id);
    }
    next.set(u.seat_id, updated);
  }

  if (next.size === 0) return { map, changed: [], needsRefetch };
  return {
    map: { ...map, berths: map.berths.map((b) => next.get(b.seat_id) ?? b) },
    changed: [...changed],
    needsRefetch,
  };
}

export function flattenUpdates(msg: SeatUpdate | SeatBatch): SeatUpdate[] {
  return msg.type === 'seat.batch' ? msg.updates : [msg];
}

/** A server snapshot: stamps every berth with the snapshot version so older updates are ignored. */
export function fromSnapshot(s: Snapshot): SeatMapData {
  return {
    ...s.data,
    berths: s.data.berths.map((b) => ({ ...b, version: s.version })),
  };
}

/** Mark ``seatIds`` as held by the current user right away (optimistic hold). */
export function markHeldByMe(map: SeatMapData, seatIds: number[]): SeatMapData {
  const ids = new Set(seatIds);
  return {
    ...map,
    berths: map.berths.map((b) =>
      ids.has(b.seat_id) ? { ...b, status: 'HELD', is_mine: true } : b,
    ),
  };
}

/** Undo :func:`markHeldByMe` for berths that are still only optimistically held. */
export function rollbackHeld(map: SeatMapData, seatIds: number[]): SeatMapData {
  const ids = new Set(seatIds);
  return {
    ...map,
    berths: map.berths.map((b) =>
      ids.has(b.seat_id) && b.is_mine
        ? { ...b, status: 'AVAILABLE', is_mine: false, hold_expires_at: null }
        : b,
    ),
  };
}

/** Compartments as ordered lists of seat ids (the visual rows of the seat map). */
export function groupByCompartment(berths: Berth[]): { compartment: number; berths: Berth[] }[] {
  const groups = new Map<number, Berth[]>();
  for (const b of [...berths].sort((a, c) => a.berth_no - c.berth_no)) {
    const list = groups.get(b.compartment_no) ?? [];
    list.push(b);
    groups.set(b.compartment_no, list);
  }
  return [...groups.entries()]
    .sort((a, b) => a[0] - b[0])
    .map(([compartment, list]) => ({ compartment, berths: list }));
}

export type NavKey = 'ArrowLeft' | 'ArrowRight' | 'ArrowUp' | 'ArrowDown' | 'Home' | 'End';

/**
 * Next berth to focus in a grid of compartments laid out ``cols`` per row.
 * Left/Right step through the flat order, Up/Down move one grid row (crossing into the
 * neighbouring compartment at its edges), Home/End jump to the first/last berth.
 */
export function moveFocus(
  rows: number[][],
  current: number,
  key: NavKey,
  cols: number,
): number | null {
  const flat = rows.flat();
  const idx = flat.indexOf(current);
  if (idx < 0) return flat[0] ?? null;
  if (key === 'Home') return flat[0] ?? null;
  if (key === 'End') return flat[flat.length - 1] ?? null;
  if (key === 'ArrowLeft') return flat[Math.max(idx - 1, 0)] ?? null;
  if (key === 'ArrowRight') return flat[Math.min(idx + 1, flat.length - 1)] ?? null;

  let ci = rows.findIndex((r) => r.includes(current));
  const pos = (rows[ci] ?? []).indexOf(current);
  const col = pos % cols;
  const row = Math.floor(pos / cols);
  const lastRow = Math.floor(((rows[ci]?.length ?? 1) - 1) / cols);
  if (key === 'ArrowDown') {
    if (row < lastRow) {
      const list = rows[ci] ?? [];
      return list[Math.min(pos + cols, list.length - 1)] ?? null;
    }
    if (ci >= rows.length - 1) return current;
    ci += 1;
    const list = rows[ci] ?? [];
    return list[Math.min(col, list.length - 1)] ?? null;
  }
  // ArrowUp
  if (row > 0) return (rows[ci] ?? [])[pos - cols] ?? null;
  if (ci === 0) return current;
  ci -= 1;
  const list = rows[ci] ?? [];
  const prevLastRow = Math.floor((list.length - 1) / cols);
  return list[Math.min(prevLastRow * cols + col, list.length - 1)] ?? null;
}
