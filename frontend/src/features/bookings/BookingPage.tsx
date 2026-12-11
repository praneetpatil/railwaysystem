import { useQuery } from '@tanstack/react-query';
import { CheckCircle2, Download, Printer, Share2 } from 'lucide-react';
import QRCode from 'qrcode';
import { useEffect, useState } from 'react';
import { useParams } from 'react-router-dom';
import { bookingApi, type BookingDetail } from '@/api/booking';
import { toApiError } from '@/api/errors';
import { BookingStepper } from '@/components/layout/BookingStepper';
import { ButtonLink } from '@/components/ui/ButtonLink';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { ErrorState } from '@/components/ui/ErrorState';
import { Skeleton } from '@/components/ui/Skeleton';
import { notify } from '@/components/ui/Toast';
import { formatMoney, formatTime } from '@/lib/format';
import { CancelDialog } from './CancelDialog';
import { BookingStatusBadge, PaxBadge } from './statusBadge';

function useQr(text: string): string | null {
  const [url, setUrl] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    QRCode.toDataURL(text, { margin: 1, width: 160 })
      .then((u) => live && setUrl(u))
      .catch(() => live && setUrl(null));
    return () => {
      live = false;
    };
  }, [text]);
  return url;
}

export function pnrShareUrl(pnr: string): string {
  return `${window.location.origin}/pnr?pnr=${pnr}`;
}

export function BookingPage() {
  const pnr = useParams().pnr ?? '';
  const [cancelOpen, setCancelOpen] = useState(false);
  const [downloading, setDownloading] = useState(false);
  const q = useQuery({ queryKey: ['booking', pnr], queryFn: () => bookingApi.detail(pnr) });
  const qr = useQr(pnrShareUrl(pnr));

  if (q.isPending) return <Skeleton className="my-8 h-96 w-full" aria-busy="true" />;
  if (q.isError) {
    return <ErrorState message={toApiError(q.error).message} onRetry={() => void q.refetch()} />;
  }
  const b: BookingDetail = q.data;
  const cancellable = b.passengers.some((p) => p.status !== 'CAN');

  const download = async () => {
    setDownloading(true);
    try {
      const blob = await bookingApi.ticketPdf(pnr);
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `ticket-${pnr}.pdf`;
      a.click();
      URL.revokeObjectURL(url);
    } catch (err) {
      notify.error(toApiError(err).message);
    } finally {
      setDownloading(false);
    }
  };

  const share = async () => {
    const url = pnrShareUrl(pnr);
    try {
      if (navigator.share) {
        await navigator.share({ title: `PNR ${pnr}`, url });
      } else {
        await navigator.clipboard.writeText(url);
        notify.success('Link copied');
      }
    } catch {
      /* the user closed the share sheet */
    }
  };

  const ok =
    b.booking_status === 'CONFIRMED' ||
    b.booking_status === 'RAC' ||
    b.booking_status === 'WAITLISTED';

  return (
    <div className="flex flex-col gap-6 pb-8">
      <div className="print:hidden">
        <BookingStepper current={3} />
      </div>
      <header className="flex flex-col items-center gap-2 pt-4 text-center print:hidden">
        {ok && (
          <CheckCircle2
            aria-hidden
            className="h-14 w-14 text-success motion-safe:animate-bounce motion-reduce:animate-none"
          />
        )}
        <h1 className="text-h1">
          {b.booking_status === 'CONFIRMED'
            ? 'Booking confirmed'
            : b.booking_status === 'CANCELLED'
              ? 'Booking cancelled'
              : 'Your booking'}
        </h1>
        <p className="text-small text-text-muted">
          PNR <span className="font-mono text-body font-semibold">{b.pnr}</span>
        </p>
      </header>

      <Card
        aria-label="E-ticket"
        className="mx-auto w-full max-w-2xl print:max-w-none print:border-0 print:p-0 print:shadow-none"
      >
        {/* The page heading is hidden on paper, so the printed ticket carries its own. */}
        <div className="mb-4 hidden items-baseline justify-between border-b-2 border-text pb-2 print:flex">
          <p className="text-h2 font-semibold text-primary">RailSeat e-ticket</p>
          <p className="text-body">
            PNR <span className="font-mono text-h2 font-semibold">{b.pnr}</span>
          </p>
        </div>
        <div className="flex flex-nowrap items-start justify-between gap-4">
          <div>
            <h2 className="text-h2">
              {b.train_name}{' '}
              <span className="font-mono text-small font-normal text-text-muted">{b.train_no}</span>
            </h2>
            <p className="text-small text-text-muted">
              {b.journey_date} · {b.class_code} · {b.quota_code}
            </p>
            <p className="mt-1">
              <BookingStatusBadge status={b.booking_status} />
            </p>
          </div>
          {qr && <img src={qr} alt={`QR code for PNR ${b.pnr}`} width={96} height={96} />}
        </div>

        <div className="my-4 flex items-center gap-4">
          <div>
            <p className="font-mono text-h2">
              {b.from_station.departure ? formatTime(b.from_station.departure) : ''}
            </p>
            <p className="text-small">
              {b.from_station.code} · {b.from_station.name}
            </p>
          </div>
          <div aria-hidden className="flex-1 border-t border-dashed border-border" />
          <div className="text-right">
            <p className="font-mono text-h2">
              {b.to_station.arrival ? formatTime(b.to_station.arrival) : ''}
            </p>
            <p className="text-small">
              {b.to_station.code} · {b.to_station.name}
            </p>
          </div>
        </div>

        <div className="overflow-x-auto print:overflow-visible">
          <table className="w-full text-left text-small">
            <caption className="sr-only">Passengers</caption>
            <thead>
              <tr className="border-b border-border text-text-muted">
                <th className="py-2 pr-3 font-medium">Passenger</th>
                <th className="py-2 pr-3 font-medium">Age / sex</th>
                <th className="py-2 pr-3 font-medium">Berth</th>
                <th className="py-2 pr-3 font-medium">Status</th>
                <th className="py-2 text-right font-medium">Fare</th>
              </tr>
            </thead>
            <tbody>
              {b.passengers.map((p) => (
                <tr key={p.passenger_id} className="border-b border-border last:border-0">
                  <td className="py-2 pr-3">{p.name}</td>
                  <td className="py-2 pr-3">
                    {p.age} / {p.gender}
                  </td>
                  <td className="py-2 pr-3 font-mono">{p.seat_label ?? '-'}</td>
                  <td className="py-2 pr-3">
                    <PaxBadge status={p.status} />
                  </td>
                  <td className="py-2 text-right font-mono tabular-nums">{formatMoney(p.fare)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="mt-4 text-right font-semibold">
          Total <span className="font-mono">{formatMoney(b.total_fare)}</span>
        </p>
        <p className="mt-6 hidden border-t border-border pt-2 text-caption text-text-muted print:block">
          Carry a valid photo ID during the journey. Scan the QR code or check PNR {b.pnr} for the
          latest status.
        </p>
      </Card>

      <div className="mx-auto flex flex-wrap justify-center gap-3 print:hidden">
        <Button loading={downloading} onClick={() => void download()}>
          <Download aria-hidden className="mr-2 h-4 w-4" />
          Download PDF
        </Button>
        <Button variant="secondary" onClick={() => window.print()}>
          <Printer aria-hidden className="mr-2 h-4 w-4" />
          Print
        </Button>
        <Button variant="secondary" onClick={() => void share()}>
          <Share2 aria-hidden className="mr-2 h-4 w-4" />
          Share link
        </Button>
        {cancellable && (
          <Button variant="danger" onClick={() => setCancelOpen(true)}>
            Cancel tickets
          </Button>
        )}
        <ButtonLink to="/bookings" variant="ghost">
          My bookings
        </ButtonLink>
      </div>
      <CancelDialog booking={b} open={cancelOpen} onClose={() => setCancelOpen(false)} />
    </div>
  );
}
