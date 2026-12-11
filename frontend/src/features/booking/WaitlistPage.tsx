import { useRef, useState } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { bookingApi, type HoldPassenger } from '@/api/booking';
import { toApiError } from '@/api/errors';
import { ButtonLink } from '@/components/ui/ButtonLink';
import { EmptyState } from '@/components/ui/EmptyState';
import { notify } from '@/components/ui/Toast';
import { PassengersForm } from './PassengersForm';

/** RAC / waitlist booking when no confirmed berth is free (no seats are held). */
export function WaitlistPage() {
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const run = Number(params.get('run'));
  const from = params.get('from') ?? '';
  const to = params.get('to') ?? '';
  const cls = params.get('class') ?? '';
  const quota = params.get('quota') ?? 'GN';
  const pax = Math.min(Math.max(Number(params.get('pax')) || 1, 1), 6);
  const [busy, setBusy] = useState(false);
  const key = useRef(crypto.randomUUID());

  if (!run || !from || !to || !cls) {
    return (
      <EmptyState
        title="Choose a train first"
        action={<ButtonLink to="/search">Search trains</ButtonLink>}
      />
    );
  }

  const submit = async (passengers: HoldPassenger[]) => {
    setBusy(true);
    try {
      const b = await bookingApi.createWaitlist(
        {
          run_id: run,
          from_station: from,
          to_station: to,
          class_code: cls,
          quota_code: quota,
          passengers,
        },
        key.current,
      );
      notify.success(`Booked with status ${b.booking_status}`);
      navigate(`/booking/${b.pnr}`, { replace: true });
    } catch (err) {
      key.current = crypto.randomUUID();
      notify.error(toApiError(err).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="mx-auto flex max-w-3xl flex-col gap-4 py-6">
      <h1 className="text-h1">RAC / waitlist booking</h1>
      <p className="text-small text-text-muted">
        {from} → {to} · {cls} · {quota}. No berth is held: your position is assigned now and
        improves as others cancel.
      </p>
      <PassengersForm
        count={pax}
        submitLabel="Book RAC / waitlist"
        busy={busy}
        hideBerthPreference
        onSubmit={submit}
      />
    </div>
  );
}
