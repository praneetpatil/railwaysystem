import { useMemo, useRef, useState, type KeyboardEvent } from 'react';
import type { Berth as BerthData } from '@/api/catalog';
import { Berth } from '@/components/ui/Berth';
import { groupByCompartment, moveFocus, type NavKey } from './seatState';

const COLS = 4;
const NAV_KEYS = new Set<string>([
  'ArrowLeft',
  'ArrowRight',
  'ArrowUp',
  'ArrowDown',
  'Home',
  'End',
]);

export interface SeatMapProps {
  coachLabel: string;
  berths: BerthData[];
  selected: ReadonlySet<number>;
  onToggle: (berth: BerthData) => void;
  /** Seats to pulse (just changed through a live update). */
  pulsing?: ReadonlySet<number>;
  /** Admin mode: any berth can be selected, whatever its status. */
  adminMode?: boolean;
}

/**
 * Berth grid of one coach, grouped by compartment. One berth is in the tab order (roving
 * tabindex); arrow keys move between berths, Home/End jump to the first/last one.
 */
export function SeatMap({
  coachLabel,
  berths,
  selected,
  onToggle,
  pulsing,
  adminMode = false,
}: SeatMapProps) {
  const groups = useMemo(() => groupByCompartment(berths), [berths]);
  const rows = useMemo(() => groups.map((g) => g.berths.map((b) => b.seat_id)), [groups]);
  const [focusId, setFocusId] = useState<number | null>(null);
  const refs = useRef(new Map<number, HTMLButtonElement>());
  const tabStop = focusId !== null && refs.current.has(focusId) ? focusId : (rows[0]?.[0] ?? null);

  const onKeyDown = (e: KeyboardEvent<HTMLButtonElement>, seatId: number) => {
    if (!NAV_KEYS.has(e.key)) return;
    e.preventDefault();
    const target = moveFocus(rows, seatId, e.key as NavKey, COLS);
    if (target !== null) {
      setFocusId(target);
      refs.current.get(target)?.focus();
    }
  };

  return (
    <div role="group" aria-label={`Coach ${coachLabel} seat map`} className="flex flex-col gap-4">
      {groups.map((g) => (
        <div
          key={g.compartment}
          role="group"
          aria-label={`Compartment ${g.compartment}`}
          className="rounded-lg border border-border bg-surface p-3"
        >
          <p className="mb-2 text-caption text-text-muted">Compartment {g.compartment}</p>
          <div className="grid grid-cols-4 justify-items-center gap-2 sm:gap-3">
            {g.berths.map((b) => (
              <Berth
                key={b.seat_id}
                ref={(el) => {
                  if (el) refs.current.set(b.seat_id, el);
                  else refs.current.delete(b.seat_id);
                }}
                coachLabel={coachLabel}
                number={b.berth_no}
                type={b.berth_type}
                status={b.status}
                selected={selected.has(b.seat_id) && !b.is_mine}
                quota={b.quota_code}
                selectable={adminMode}
                pulse={pulsing?.has(b.seat_id) ?? false}
                tabIndex={b.seat_id === tabStop ? 0 : -1}
                onFocus={() => setFocusId(b.seat_id)}
                onKeyDown={(e) => onKeyDown(e, b.seat_id)}
                onToggle={() => onToggle(b)}
              />
            ))}
          </div>
        </div>
      ))}
    </div>
  );
}
