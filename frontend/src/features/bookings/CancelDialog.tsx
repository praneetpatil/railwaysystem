import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useEffect, useState } from 'react';
import { bookingApi, type BookingDetail } from '@/api/booking';
import { toApiError } from '@/api/errors';
import { Button } from '@/components/ui/Button';
import { Dialog } from '@/components/ui/Dialog';
import { notify } from '@/components/ui/Toast';
import { formatMoney } from '@/lib/format';
import { PaxBadge } from './statusBadge';

export interface CancelDialogProps {
  booking: BookingDetail;
  open: boolean;
  onClose: () => void;
}

/** Choose passengers, see the refund estimate from the server, then confirm. */
export function CancelDialog({ booking, open, onClose }: CancelDialogProps) {
  const qc = useQueryClient();
  const active = booking.passengers.filter((p) => p.status !== 'CAN');
  const [selected, setSelected] = useState<number[]>([]);

  useEffect(() => {
    if (open) setSelected(active.map((p) => p.passenger_id));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, booking.pnr]);

  const sorted = [...selected].sort((a, b) => a - b);
  const preview = useQuery({
    queryKey: ['cancel-preview', booking.pnr, sorted],
    queryFn: () => bookingApi.cancelPreview(booking.pnr, sorted),
    enabled: open && sorted.length > 0,
  });
  const refund = (preview.data ?? []).reduce((sum, r) => sum + Number(r.refund_amount), 0);

  const cancel = useMutation({
    mutationFn: () => bookingApi.cancel(booking.pnr, sorted),
    onSuccess: async (res) => {
      notify.success(
        res.booking_status === 'CANCELLED' ? 'Booking cancelled' : 'Selected passengers cancelled',
      );
      await Promise.all([
        qc.invalidateQueries({ queryKey: ['booking', booking.pnr] }),
        qc.invalidateQueries({ queryKey: ['bookings'] }),
      ]);
      onClose();
    },
    onError: (err) => notify.error(toApiError(err).message),
  });

  const toggle = (id: number) =>
    setSelected((s) => (s.includes(id) ? s.filter((x) => x !== id) : [...s, id]));

  return (
    <Dialog
      open={open}
      onClose={onClose}
      title="Cancel tickets"
      description={`PNR ${booking.pnr}. Choose who to cancel.`}
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>
            Keep tickets
          </Button>
          <Button
            variant="danger"
            loading={cancel.isPending}
            disabled={sorted.length === 0}
            onClick={() => cancel.mutate()}
          >
            Cancel {sorted.length || ''} {sorted.length === 1 ? 'passenger' : 'passengers'}
          </Button>
        </>
      }
    >
      <ul className="flex flex-col gap-2">
        {active.map((p) => (
          <li key={p.passenger_id}>
            <label className="flex min-h-11 cursor-pointer items-center gap-3 rounded-md border border-border px-3">
              <input
                type="checkbox"
                className="h-4 w-4"
                checked={selected.includes(p.passenger_id)}
                onChange={() => toggle(p.passenger_id)}
              />
              <span className="flex-1">{p.name}</span>
              <PaxBadge status={p.status} />
            </label>
          </li>
        ))}
      </ul>
      <div
        role="status"
        aria-live="polite"
        className="mt-4 rounded-md bg-primary-soft p-3 text-small"
      >
        {sorted.length === 0 ? (
          'Choose at least one passenger.'
        ) : preview.isPending ? (
          'Working out your refund...'
        ) : preview.isError ? (
          toApiError(preview.error).message
        ) : (
          <>
            Estimated refund: <strong className="font-mono">{formatMoney(refund)}</strong>
            <ul className="mt-1 text-text-muted">
              {preview.data.map((r) => (
                <li key={r.passenger_id}>
                  {r.name}: charge {formatMoney(r.cancellation_charge)}, refund{' '}
                  {formatMoney(r.refund_amount)}
                </li>
              ))}
            </ul>
          </>
        )}
      </div>
    </Dialog>
  );
}
