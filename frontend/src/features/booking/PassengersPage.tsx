import { useQueryClient } from '@tanstack/react-query';
import { ArrowLeft } from 'lucide-react';
import { useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import { bookingApi, type HoldPassenger } from '@/api/booking';
import { toApiError } from '@/api/errors';
import { BookingStepper } from '@/components/layout/BookingStepper';
import { ButtonLink } from '@/components/ui/ButtonLink';
import { Button } from '@/components/ui/Button';
import { CountdownTimer } from '@/components/ui/CountdownTimer';
import { Dialog } from '@/components/ui/Dialog';
import { EmptyState } from '@/components/ui/EmptyState';
import { ErrorState } from '@/components/ui/ErrorState';
import { Skeleton } from '@/components/ui/Skeleton';
import { notify } from '@/components/ui/Toast';
import { HoldSidebar } from './HoldSidebar';
import { PassengersForm } from './PassengersForm';
import { holdKey, useHold, useLeaveWarning } from './useHold';

/** Shared "this hold is gone" screen. */
export function HoldGone({ expired }: { expired: boolean }) {
  return (
    <EmptyState
      title={expired ? 'Your seat hold has expired' : 'This hold is no longer active'}
      description="The berths were released. Start again to pick seats."
      action={<ButtonLink to="/search">Search trains</ButtonLink>}
    />
  );
}

export function PassengersPage() {
  const holdId = Number(useParams().holdId);
  const navigate = useNavigate();
  const qc = useQueryClient();
  const { data: hold, isPending, isError, error, refetch, deadline } = useHold(holdId);
  const [saving, setSaving] = useState(false);
  const [leaving, setLeaving] = useState(false);
  const [expired, setExpired] = useState(false);
  useLeaveWarning(Boolean(hold) && hold?.status === 'ACTIVE');

  if (isPending) return <Skeleton className="my-8 h-96 w-full" aria-busy="true" />;
  if (isError) {
    return <ErrorState message={toApiError(error).message} onRetry={() => void refetch()} />;
  }
  if (hold.status !== 'ACTIVE' || expired)
    return <HoldGone expired={hold.status === 'EXPIRED' || expired} />;

  const save = async (passengers: HoldPassenger[]) => {
    setSaving(true);
    try {
      await bookingApi.setPassengers(holdId, passengers);
      await qc.invalidateQueries({ queryKey: holdKey(holdId) });
      navigate(`/book/${holdId}/pay`);
    } catch (err) {
      notify.error(toApiError(err).message);
    } finally {
      setSaving(false);
    }
  };

  const release = async () => {
    try {
      await bookingApi.releaseHold(holdId);
    } catch {
      /* it expires on its own */
    }
    navigate(
      `/runs/${hold.run_id}/seats?${new URLSearchParams({
        from: hold.from_station,
        to: hold.to_station,
        class: hold.class_code,
        quota: hold.quota_code,
      }).toString()}`,
    );
  };

  return (
    <>
      <BookingStepper
        current={1}
        timer={
          deadline !== null && (
            <CountdownTimer expiresAt={deadline} onExpire={() => setExpired(true)} />
          )
        }
      />
      <div className="grid gap-6 py-6 lg:grid-cols-[1fr_20rem]">
        <section aria-label="Passenger details">
          <h1 className="mb-4 text-h1">Passenger details</h1>
          <PassengersForm
            count={hold.passengers.length || hold.fare_quote.pax_count}
            initial={hold.passengers as Partial<HoldPassenger>[]}
            submitLabel="Continue to payment"
            busy={saving}
            onSubmit={save}
            secondary={
              <Button type="button" variant="secondary" size="lg" onClick={() => setLeaving(true)}>
                <ArrowLeft aria-hidden className="mr-2 h-4 w-4" />
                Change seats
              </Button>
            }
          />
        </section>
        <HoldSidebar hold={hold} />
      </div>
      <Dialog
        open={leaving}
        onClose={() => setLeaving(false)}
        title="Release your held seats?"
        description="Going back frees these berths for other passengers."
        footer={
          <>
            <Button variant="secondary" onClick={() => setLeaving(false)}>
              Keep my seats
            </Button>
            <Button variant="danger" onClick={() => void release()}>
              Release and go back
            </Button>
          </>
        }
      />
    </>
  );
}
