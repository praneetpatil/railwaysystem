import { cn } from '@/lib/cn';

export type LiveStatus = 'connected' | 'reconnecting' | 'offline';

const config: Record<LiveStatus, { label: string; dot: string }> = {
  connected: { label: 'Live', dot: 'bg-success' },
  reconnecting: { label: 'Reconnecting', dot: 'bg-warning' },
  offline: { label: 'Offline', dot: 'bg-danger' },
};

export interface LiveDotProps {
  status: LiveStatus;
  /** Show the word next to the dot (default). Colour is never the only signal. */
  showLabel?: boolean;
  className?: string;
}

export function LiveDot({ status, showLabel = true, className }: LiveDotProps) {
  const { label, dot } = config[status];
  return (
    <span
      role="status"
      aria-live="polite"
      data-status={status}
      className={cn('inline-flex items-center gap-1.5 text-caption text-text-muted', className)}
    >
      <span
        aria-hidden
        className={cn(
          'h-2.5 w-2.5 rounded-full',
          dot,
          status === 'reconnecting' && 'animate-pulse motion-reduce:animate-none',
        )}
      />
      <span className={showLabel ? undefined : 'sr-only'}>{label}</span>
    </span>
  );
}
