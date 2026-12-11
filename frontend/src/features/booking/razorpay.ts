import type { Order } from '@/api/booking';

const SCRIPT_URL = 'https://checkout.razorpay.com/v1/checkout.js';

interface RazorpayResponse {
  razorpay_order_id: string;
  razorpay_payment_id: string;
  razorpay_signature: string;
}
interface RazorpayOptions {
  key: string;
  amount: number;
  currency: string;
  order_id: string;
  name: string;
  prefill: Order['prefill'];
  handler: (r: RazorpayResponse) => void;
  modal: { ondismiss: () => void };
}
type RazorpayCtor = new (o: RazorpayOptions) => { open: () => void };

let loading: Promise<RazorpayCtor> | null = null;

/** Load Razorpay Checkout once, only when a real (non fake) payment is started. */
export function loadRazorpay(): Promise<RazorpayCtor> {
  const existing = (window as unknown as { Razorpay?: RazorpayCtor }).Razorpay;
  if (existing) return Promise.resolve(existing);
  loading ??= new Promise<RazorpayCtor>((resolve, reject) => {
    const s = document.createElement('script');
    s.src = SCRIPT_URL;
    s.async = true;
    s.onload = () => resolve((window as unknown as { Razorpay: RazorpayCtor }).Razorpay);
    s.onerror = () => {
      loading = null;
      reject(new Error('Could not load the payment window. Check your connection.'));
    };
    document.head.appendChild(s);
  });
  return loading;
}

export async function openRazorpayCheckout(
  order: Order,
  cb: { onPaid: (r: RazorpayResponse) => void | Promise<void>; onDismiss: () => void },
): Promise<void> {
  const Razorpay = await loadRazorpay();
  new Razorpay({
    key: order.key_id,
    amount: order.amount_paise,
    currency: order.currency,
    order_id: order.order_id,
    name: 'RailSeat',
    prefill: order.prefill,
    handler: (r) => void cb.onPaid(r),
    modal: { ondismiss: cb.onDismiss },
  }).open();
}
