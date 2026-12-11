import { useEffect, useRef, useState } from 'react';
import { cn } from '@/lib/cn';

export interface CountdownTimerProps {
  /** When the hold expires (ISO string, epoch ms or Date). */
  expiresAt: string | number | Date;
  /** Server clock minus client clock in ms, so a wrong device clock does not matter. */
  serverOffsetMs?: number;
  /** Turns amber at this many seconds left (default 120 = 2:00). */
  amberAtSeconds?: number;
  /** Turns red at or below this many seconds left (default 59 = 0:59). */
  redAtSeconds?: number;
  /** Called once when this many seconds are left (default 60: "1 minute left"). */
  warnAtSeconds?: number;
  onWarning?: () => void;
  onExpire?: () => void;
  className?: string;
}

const toMs = (v: string | number | Date): number =>
  v instanceof Date ? v.getTime() : new Date(v).getTime();

export function formatClock(totalSeconds: number): string {
  const s = Math.max(0, Math.floor(totalSeconds));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;
}

/** Counts down to ``expiresAt``; amber at 2:00, red at 0:59, announces 1:00 and expiry. */
export function CountdownTimer({
  expiresAt,
  serverOffsetMs = 0,
  amberAtSeconds = 120,
  redAtSeconds = 59,
  warnAtSeconds = 60,
  onWarning,
  onExpire,
  className,
}: CountdownTimerProps) {
  const deadline = toMs(expiresAt);
  const remainingNow = () =>
    Math.max(0, Math.ceil((deadline - (Date.now() + serverOffsetMs)) / 1000));
  const [remaining, setRemaining] = useState(remainingNow);
  const [announcement, setAnnouncement] = useState('');
  const fired = useRef({ warn: false, expire: false });
  const callbacks = useRef({ onWarning, onExpire });
  callbacks.current = { onWarning, onExpire };

  useEffect(() => {
    fired.current = { warn: false, expire: false };
    const tick = () => {
      const left = Math.max(0, Math.ceil((deadline - (Date.now() + serverOffsetMs)) / 1000));
      setRemaining(left);
      if (left <= warnAtSeconds && left > 0 && !fired.current.warn) {
        fired.current.warn = true;
        setAnnouncement('1 minute left to pay');
        callbacks.current.onWarning?.();
      }
      if (left === 0 && !fired.current.expire) {
        fired.current.expire = true;
        setAnnouncement('Time expired');
        callbacks.current.onExpire?.();
      }
    };
    tick();
    const timer = setInterval(tick, 250);
    return () => clearInterval(timer);
  }, [deadline, serverOffsetMs, warnAtSeconds]);

  const tone =
    remaining <= redAtSeconds
      ? 'text-danger'
      : remaining <= amberAtSeconds
        ? 'text-warning'
        : 'text-text';
  return (
    <span className={cn('inline-flex items-center gap-1', className)}>
      <span className="sr-only">Time left to pay: </span>
      <time
        role="timer"
        aria-live="off"
        data-tone={
          remaining <= redAtSeconds ? 'red' : remaining <= amberAtSeconds ? 'amber' : 'normal'
        }
        className={cn('font-mono text-h2 tabular-nums', tone)}
      >
        {formatClock(remaining)}
      </time>
      <span className="sr-only" role="status" aria-live="assertive">
        {announcement}
      </span>
    </span>
  );
}
