import { useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { paymentsApi, type Order, type PayMethod, type PaymentResult } from '@/api/booking';
import { toApiError } from '@/api/errors';
import { BookingStepper } from '@/components/layout/BookingStepper';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { CountdownTimer } from '@/components/ui/CountdownTimer';
import { Dialog } from '@/components/ui/Dialog';
import { ErrorState } from '@/components/ui/ErrorState';
import { Skeleton } from '@/components/ui/Skeleton';
import { notify } from '@/components/ui/Toast';
import { useUserEvents } from '@/hooks/useUserEvents';
import { formatMoney } from '@/lib/format';
import { HoldGone } from './PassengersPage';
import { HoldSidebar } from './HoldSidebar';
import { openRazorpayCheckout } from './razorpay';
import { useHold, useLeaveWarning } from './useHold';

const METHODS: { value: PayMethod; label: string }[] = [
  { value: 'UPI', label: 'UPI' },
  { value: 'CARD', label: 'Credit / debit card' },
  { value: 'NETBANKING', label: 'Net banking' },
  { value: 'WALLET', label: 'Wallet' },
];

export const isFakeOrder = (o: Order): boolean => o.key_id.includes('fake');

export function PaymentPage() {
  const holdId = Number(useParams().holdId);
  const navigate = useNavigate();
  const { data: hold, isPending, isError, error, refetch, deadline } = useHold(holdId);
  const [method, setMethod] = useState<PayMethod>('UPI');
  const [order, setOrder] = useState<Order | null>(null);
  const [busy, setBusy] = useState(false);
  const [expired, setExpired] = useState(false);
  const [failed, setFailed] = useState<string | null>(null);
  useLeaveWarning(Boolean(hold) && hold?.status === 'ACTIVE' && !failed);

  const finish = (r: PaymentResult) => {
    if (r.pnr) {
      notify.success('Payment received. Your ticket is confirmed.');
      navigate(`/booking/${r.pnr}`, { replace: true });
    } else {
      setFailed('The payment did not go through. Your seats were released.');
    }
  };

  // Fallback when the HTTP answer is slow or lost: the server tells us over the socket.
  useUserEvents((e) => {
    if (e.event === 'BOOKING_CONFIRMED' && typeof e.payload.pnr === 'string') {
      navigate(`/booking/${e.payload.pnr}`, { replace: true });
    } else if (e.event === 'PAYMENT_FAILED') {
      setFailed('The payment did not go through. Your seats were released.');
    } else if (e.event === 'HOLD_EXPIRED') {
      setExpired(true);
    }
  });

  if (isPending) return <Skeleton className="my-8 h-96 w-full" aria-busy="true" />;
  if (isError) {
    return <ErrorState message={toApiError(error).message} onRetry={() => void refetch()} />;
  }
  if (failed) {
    return <ErrorState title="Payment failed" message={failed} />;
  }
  if (hold.status !== 'ACTIVE') return <HoldGone expired={hold.status === 'EXPIRED'} />;

  const pay = async () => {
    setBusy(true);
    try {
      const o = order ?? (await paymentsApi.createOrder(holdId, method));
      setOrder(o);
      if (!isFakeOrder(o)) {
        await openRazorpayCheckout(o, {
          onPaid: async (resp) =>
            finish(await paymentsApi.verify({ payment_id: o.payment_id, ...resp })),
          onDismiss: () => setBusy(false),
        });
        return;
      }
    } catch (err) {
      notify.error(toApiError(err).message);
    }
    setBusy(false);
  };

  const simulate = async (outcome: 'success' | 'fail') => {
    if (!order) return;
    setBusy(true);
    try {
      finish(await paymentsApi.fakeComplete(order.payment_id, outcome));
    } catch (err) {
      notify.error(toApiError(err).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <BookingStepper
        current={2}
        timer={
          deadline !== null && (
            <CountdownTimer
              expiresAt={deadline}
              onWarning={() => notify.warning('1 minute left to pay')}
              onExpire={() => setExpired(true)}
            />
          )
        }
      />
      <div className="grid gap-6 py-6 lg:grid-cols-[1fr_20rem]">
        <section aria-label="Payment" className="flex flex-col gap-4">
          <h1 className="text-h1">Payment</h1>
          <Card>
            <fieldset disabled={order !== null || busy} className="flex flex-col gap-2">
              <legend className="mb-2 text-h3 font-semibold">Choose a payment method</legend>
              {METHODS.map((m) => (
                <label
                  key={m.value}
                  className="flex min-h-11 cursor-pointer items-center gap-3 rounded-md border border-border px-3"
                >
                  <input
                    type="radio"
                    name="method"
                    value={m.value}
                    checked={method === m.value}
                    onChange={() => setMethod(m.value)}
                    className="h-4 w-4"
                  />
                  {m.label}
                </label>
              ))}
            </fieldset>
          </Card>

          {order && isFakeOrder(order) ? (
            <Card className="flex flex-col gap-3" aria-label="Test payment">
              <p className="text-small text-text-muted">
                Test mode: no money moves. Choose how this payment should end.
              </p>
              <div className="flex flex-wrap gap-3">
                <Button loading={busy} onClick={() => void simulate('success')}>
                  Simulate success
                </Button>
                <Button variant="danger" disabled={busy} onClick={() => void simulate('fail')}>
                  Simulate failure
                </Button>
              </div>
            </Card>
          ) : (
            <div className="flex flex-wrap items-center gap-3">
              <Button size="lg" loading={busy} onClick={() => void pay()}>
                Pay {formatMoney(hold.fare_quote.total)}
              </Button>
              <Link to={`/book/${holdId}/passengers`} className="text-small text-primary underline">
                Back to passengers
              </Link>
            </div>
          )}
        </section>
        <HoldSidebar hold={hold} />
      </div>
      <Dialog
        open={expired}
        onClose={() => navigate('/search')}
        dismissible={false}
        title="Time is up"
        description="Your seat hold expired and the berths were released."
        footer={<Button onClick={() => navigate('/search')}>Search again</Button>}
      />
    </>
  );
}
