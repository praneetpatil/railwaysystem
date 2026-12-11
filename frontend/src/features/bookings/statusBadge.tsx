import { Badge, type BadgeVariant } from '@/components/ui/Badge';

/** "CNF", "RAC/3", "WL/12", "CAN" -> badge colour; the text always carries the status. */
export function paxVariant(status: string): BadgeVariant {
  // "CNF", "RAC/2", "WL/7", "CAN" and the PNR view's "CNF A1/1/LB"
  const head = /^(CNF|RAC|WL|CAN)/.exec(status)?.[1];
  return head === 'CNF' || head === 'RAC' || head === 'WL' || head === 'CAN' ? head : 'neutral';
}

export function PaxBadge({ status, pulse }: { status: string; pulse?: boolean }) {
  return (
    <Badge variant={paxVariant(status)} className={pulse ? 'animate-pulse-ring' : undefined}>
      {status}
    </Badge>
  );
}

const BOOKING_LABELS: Record<string, string> = {
  CONFIRMED: 'Confirmed',
  RAC: 'RAC',
  WAITLISTED: 'Waitlisted',
  PARTIALLY_CANCELLED: 'Partly cancelled',
  CANCELLED: 'Cancelled',
  CHART_DROPPED: 'Chart dropped',
};

export function bookingLabel(status: string): string {
  return BOOKING_LABELS[status] ?? status;
}

export function bookingVariant(status: string): BadgeVariant {
  if (status === 'CONFIRMED') return 'CNF';
  if (status === 'RAC') return 'RAC';
  if (status === 'WAITLISTED') return 'WL';
  if (status === 'CANCELLED' || status === 'CHART_DROPPED') return 'CAN';
  return 'neutral';
}

export function BookingStatusBadge({ status }: { status: string }) {
  return <Badge variant={bookingVariant(status)}>{bookingLabel(status)}</Badge>;
}
