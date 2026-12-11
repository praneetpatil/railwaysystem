import { useQuery, useQueryClient } from '@tanstack/react-query';
import { BookOpenCheck } from 'lucide-react';
import { useState } from 'react';
import { Link } from 'react-router-dom';
import { bookingApi, type BookingListItem } from '@/api/booking';
import { toApiError } from '@/api/errors';
import { ButtonLink } from '@/components/ui/ButtonLink';
import { Card } from '@/components/ui/Card';
import { EmptyState } from '@/components/ui/EmptyState';
import { ErrorState } from '@/components/ui/ErrorState';
import { Skeleton } from '@/components/ui/Skeleton';
import { Tabs } from '@/components/ui/Tabs';
import { notify } from '@/components/ui/Toast';
import { useUserEvents } from '@/hooks/useUserEvents';
import { formatMoney } from '@/lib/format';
import { BookingStatusBadge, PaxBadge } from './statusBadge';

type Tab = 'upcoming' | 'past' | 'cancelled';

const isCancelled = (b: BookingListItem) => b.booking_status === 'CANCELLED';

export function BookingCard({ booking, pulse }: { booking: BookingListItem; pulse?: boolean }) {
  return (
    <Card aria-label={`PNR ${booking.pnr}`} className="flex flex-col gap-3">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h3 className="text-h3 font-semibold">
            {booking.train_name}{' '}
            <span className="font-mono text-small font-normal text-text-muted">
              {booking.train_no}
            </span>
          </h3>
          <p className="text-small text-text-muted">
            {booking.from_station} → {booking.to_station ?? '-'} · {booking.journey_date} ·{' '}
            {booking.class_code}
          </p>
        </div>
        <BookingStatusBadge status={booking.booking_status} />
      </div>
      <ul className="flex flex-wrap gap-x-4 gap-y-1 text-small" aria-label="Passengers">
        {booking.passengers.map((p, i) => (
          <li key={`${p.name}-${i}`} className="flex items-center gap-2">
            {p.name} <PaxBadge status={p.status} pulse={pulse ?? false} />
          </li>
        ))}
      </ul>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-small">
          PNR <span className="font-mono font-semibold">{booking.pnr}</span> ·{' '}
          <span className="font-mono">{formatMoney(booking.total_fare)}</span>
        </p>
        <Link
          to={`/booking/${booking.pnr}`}
          aria-label={`View ticket ${booking.pnr}`}
          className="inline-flex min-h-9 items-center rounded-md border border-border bg-surface px-3 text-small font-medium hover:bg-primary-soft"
        >
          View ticket
        </Link>
      </div>
    </Card>
  );
}

function List({ tab }: { tab: Tab }) {
  const [pulsing, setPulsing] = useState<string | null>(null);
  const qc = useQueryClient();
  const q = useQuery({
    queryKey: ['bookings', tab],
    queryFn: async () => {
      if (tab === 'cancelled') return bookingApi.list({ status: 'CANCELLED' });
      return (await bookingApi.list({ when: tab })).filter((b) => !isCancelled(b));
    },
  });

  useUserEvents((e) => {
    if (e.event !== 'WAITLIST_PROMOTED' && e.event !== 'BOOKING_CANCELLED') return;
    const pnr = String(e.payload.pnr ?? '');
    if (e.event === 'WAITLIST_PROMOTED') {
      notify.success(`PNR ${pnr} moved to ${String(e.payload.to ?? 'a better status')}`);
    }
    setPulsing(pnr);
    window.setTimeout(() => setPulsing(null), 1500);
    void qc.invalidateQueries({ queryKey: ['bookings'] });
    void qc.invalidateQueries({ queryKey: ['booking', pnr] });
  });

  if (q.isPending) {
    return (
      <div aria-busy="true" className="flex flex-col gap-4 pt-4">
        {[0, 1].map((i) => (
          <Skeleton key={i} className="h-32 w-full" />
        ))}
      </div>
    );
  }
  if (q.isError) {
    return <ErrorState message={toApiError(q.error).message} onRetry={() => void q.refetch()} />;
  }
  if (q.data.length === 0) {
    return (
      <EmptyState
        icon={BookOpenCheck}
        title={`No ${tab} bookings`}
        description="Your tickets will show up here."
        action={tab === 'upcoming' ? <ButtonLink to="/">Book a train</ButtonLink> : undefined}
      />
    );
  }
  return (
    <div className="flex flex-col gap-4 pt-4">
      {q.data.map((b) => (
        <BookingCard key={b.pnr} booking={b} pulse={pulsing === b.pnr} />
      ))}
    </div>
  );
}

export function BookingsPage() {
  const [tab, setTab] = useState<Tab>('upcoming');
  return (
    <div className="flex flex-col gap-4 py-6">
      <h1 className="text-h1">My bookings</h1>
      <Tabs
        label="Booking filters"
        value={tab}
        onChange={(id) => setTab(id as Tab)}
        tabs={[
          { id: 'upcoming', label: 'Upcoming', content: <List tab="upcoming" /> },
          { id: 'past', label: 'Past', content: <List tab="past" /> },
          { id: 'cancelled', label: 'Cancelled', content: <List tab="cancelled" /> },
        ]}
      />
    </div>
  );
}
