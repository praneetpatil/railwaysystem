import { api } from './client';
import type { components } from './schema';

type S = components['schemas'];

export type Hold = S['Hold'];
export type HoldPassenger = S['HoldPassenger'];
export type HoldStatus = S['HoldStatus'];
export type FareQuote = S['FareQuote'];
export type BookingListItem = S['BookingListItem'];
export type BookingDetail = S['BookingDetail'];
export type BookingPassenger = S['BookingPassenger'];
export type PnrStatusRow = S['PnrStatusRow'];
export type CancelPreviewRow = S['CancelPreviewRow'];
export type CancelResult = S['CancelResult'];
export type Order = S['Order'];
export type PaymentResult = S['PaymentResult'];
export type PayMethod = S['MethodEnum'];

export interface CreateHoldInput {
  run_id: number;
  from_station: string;
  to_station: string;
  class_code: string;
  quota_code: string;
  passengers: HoldPassenger[];
  seat_ids?: number[];
  auto_allocate?: boolean;
}

export interface WaitlistInput {
  run_id: number;
  from_station: string;
  to_station: string;
  class_code: string;
  quota_code: string;
  passengers: HoldPassenger[];
}

export type BookingWhen = 'upcoming' | 'past';

export const bookingApi = {
  async createHold(input: CreateHoldInput, idempotencyKey: string): Promise<Hold> {
    const { data } = await api.post<Hold>('/booking/holds/', input, {
      headers: { 'Idempotency-Key': idempotencyKey },
    });
    return data;
  },
  async getHold(holdId: number): Promise<HoldStatus> {
    const { data } = await api.get<HoldStatus>(`/booking/holds/${holdId}/`);
    return data;
  },
  async setPassengers(holdId: number, passengers: HoldPassenger[]): Promise<void> {
    await api.put(`/booking/holds/${holdId}/passengers/`, { passengers });
  },
  async releaseHold(holdId: number): Promise<void> {
    await api.delete(`/booking/holds/${holdId}/`);
  },
  async createWaitlist(input: WaitlistInput, idempotencyKey: string): Promise<BookingDetail> {
    const { data } = await api.post<BookingDetail>('/booking/waitlist/', input, {
      headers: { 'Idempotency-Key': idempotencyKey },
    });
    return data;
  },
  async list(params: { when?: BookingWhen; status?: string }): Promise<BookingListItem[]> {
    const { data } = await api.get<{ results: BookingListItem[] }>('/booking/bookings/', {
      params,
    });
    return data.results;
  },
  async detail(pnr: string): Promise<BookingDetail> {
    const { data } = await api.get<BookingDetail>(`/booking/bookings/${pnr}/`);
    return data;
  },
  async pnrStatus(pnr: string): Promise<PnrStatusRow[]> {
    const { data } = await api.get<PnrStatusRow[]>(`/booking/pnr-status/${pnr}/`);
    return data;
  },
  async cancelPreview(pnr: string, passengerIds: number[]): Promise<CancelPreviewRow[]> {
    const { data } = await api.get<CancelPreviewRow[]>(`/booking/bookings/${pnr}/cancel-preview/`, {
      params: passengerIds.length ? { passenger_ids: passengerIds.join(',') } : {},
    });
    return data;
  },
  async cancel(pnr: string, passengerIds: number[] | null): Promise<CancelResult> {
    const { data } = await api.post<CancelResult>(
      `/booking/bookings/${pnr}/cancel/`,
      passengerIds ? { passenger_ids: passengerIds } : {},
    );
    return data;
  },
  async ticketPdf(pnr: string): Promise<Blob> {
    const { data } = await api.get<Blob>(`/booking/bookings/${pnr}/ticket.pdf`, {
      responseType: 'blob',
    });
    return data;
  },
};

export const paymentsApi = {
  async createOrder(holdId: number, method: PayMethod): Promise<Order> {
    const { data } = await api.post<Order>('/payments/order/', { hold_id: holdId, method });
    return data;
  },
  async verify(body: {
    payment_id: number;
    razorpay_order_id: string;
    razorpay_payment_id: string;
    razorpay_signature: string;
  }): Promise<PaymentResult> {
    const { data } = await api.post<PaymentResult>('/payments/verify/', body);
    return data;
  },
  async fakeComplete(paymentId: number, outcome: 'success' | 'fail'): Promise<PaymentResult> {
    const { data } = await api.post<PaymentResult>('/payments/fake/complete/', {
      payment_id: paymentId,
      outcome,
    });
    return data;
  },
};
