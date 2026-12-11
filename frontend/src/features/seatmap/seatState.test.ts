import { berth, seatMap, update } from '@/test/seatFixtures';
import {
  fromSnapshot,
  groupByCompartment,
  markHeldByMe,
  mergeSeatUpdates,
  moveFocus,
  rollbackHeld,
} from './seatState';

describe('mergeSeatUpdates', () => {
  it('marks a berth HELD / BOOKED from a live update and reports the change', () => {
    const r = mergeSeatUpdates(seatMap(), [update(2, 'HELD')], 1, 4);
    expect(r.map.berths[1]).toMatchObject({ status: 'HELD', is_mine: false });
    expect(r.changed).toEqual([2]);
    const r2 = mergeSeatUpdates(r.map, [update(2, 'BOOKED')], 1, 4);
    expect(r2.map.berths[1]?.status).toBe('BOOKED');
  });

  it('ignores messages older than the berth version', () => {
    const base = mergeSeatUpdates(seatMap(), [update(1, 'BOOKED', { version: 500 })], 1, 4).map;
    const r = mergeSeatUpdates(base, [update(1, 'AVAILABLE', { version: 499 })], 1, 4);
    expect(r.map.berths[0]?.status).toBe('BOOKED');
    expect(r.changed).toEqual([]);
    // equal version is also stale
    const same = mergeSeatUpdates(base, [update(1, 'AVAILABLE', { version: 500 })], 1, 4);
    expect(same.map.berths[0]?.status).toBe('BOOKED');
  });

  it('applies a batch in order and later versions win', () => {
    const r = mergeSeatUpdates(
      seatMap(),
      [update(1, 'HELD', { version: 10 }), update(1, 'BOOKED', { version: 11 })],
      1,
      4,
    );
    expect(r.map.berths[0]?.status).toBe('BOOKED');
  });

  it('frees a berth only when the release covers the whole journey', () => {
    const held = seatMap({ berths: [berth(1, { status: 'HELD' })] });
    const full = mergeSeatUpdates(held, [update(1, 'AVAILABLE')], 1, 4);
    expect(full.map.berths[0]?.status).toBe('AVAILABLE');
    expect(full.needsRefetch).toBe(false);
    const partial = mergeSeatUpdates(
      held,
      [update(1, 'AVAILABLE', { from_seq: 1, to_seq: 2 })],
      1,
      4,
    );
    expect(partial.map.berths[0]?.status).toBe('HELD');
    expect(partial.needsRefetch).toBe(true);
  });

  it('ignores updates for other parts of the line', () => {
    const r = mergeSeatUpdates(seatMap(), [update(1, 'BOOKED', { from_seq: 4, to_seq: 6 })], 1, 4);
    expect(r.map.berths[0]?.status).toBe('AVAILABLE');
    expect(r.changed).toEqual([]);
  });

  it('keeps my own hold mine and never turns another hold into mine', () => {
    const mine = seatMap({ berths: [berth(1, { status: 'HELD', is_mine: true })] });
    expect(mergeSeatUpdates(mine, [update(1, 'HELD')], 1, 4).map.berths[0]?.is_mine).toBe(true);
    expect(mergeSeatUpdates(mine, [update(1, 'BOOKED')], 1, 4).map.berths[0]?.is_mine).toBe(false);
  });

  it('skips unknown seats', () => {
    const m = seatMap();
    expect(mergeSeatUpdates(m, [update(99, 'BOOKED')], 1, 4).map).toBe(m);
  });
});

describe('snapshots and optimistic marks', () => {
  it('stamps every berth with the snapshot version', () => {
    const map = fromSnapshot({ type: 'snapshot', version: 42, data: seatMap() });
    expect(map.berths.every((b) => b.version === 42)).toBe(true);
  });

  it('marks berths held-by-me and rolls them back', () => {
    const held = markHeldByMe(seatMap(), [1, 2]);
    expect(held.berths[0]).toMatchObject({ status: 'HELD', is_mine: true });
    expect(held.berths[2]?.status).toBe('AVAILABLE');
    const back = rollbackHeld(held, [1, 2]);
    expect(back.berths[0]).toMatchObject({ status: 'AVAILABLE', is_mine: false });
  });
});

describe('moveFocus (arrow-key grid navigation)', () => {
  // two compartments of 8 laid out 4 per row
  const rows = [
    [1, 2, 3, 4, 5, 6, 7, 8],
    [9, 10, 11, 12, 13, 14, 15, 16],
  ];
  it('moves left and right through the flat order', () => {
    expect(moveFocus(rows, 3, 'ArrowRight', 4)).toBe(4);
    expect(moveFocus(rows, 8, 'ArrowRight', 4)).toBe(9);
    expect(moveFocus(rows, 1, 'ArrowLeft', 4)).toBe(1);
  });
  it('moves a grid row up and down and crosses compartments', () => {
    expect(moveFocus(rows, 2, 'ArrowDown', 4)).toBe(6);
    expect(moveFocus(rows, 6, 'ArrowUp', 4)).toBe(2);
    expect(moveFocus(rows, 6, 'ArrowDown', 4)).toBe(10);
    expect(moveFocus(rows, 10, 'ArrowUp', 4)).toBe(6);
    expect(moveFocus(rows, 14, 'ArrowDown', 4)).toBe(14);
    expect(moveFocus(rows, 2, 'ArrowUp', 4)).toBe(2);
  });
  it('jumps with Home and End', () => {
    expect(moveFocus(rows, 5, 'Home', 4)).toBe(1);
    expect(moveFocus(rows, 5, 'End', 4)).toBe(16);
  });
});

it('groups berths by compartment in berth order', () => {
  const g = groupByCompartment([berth(9), berth(2), berth(1)]);
  expect(g.map((x) => [x.compartment, x.berths.map((b) => b.seat_id)])).toEqual([
    [1, [1, 2]],
    [2, [9]],
  ]);
});
