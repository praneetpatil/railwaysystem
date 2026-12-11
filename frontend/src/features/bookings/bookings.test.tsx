import { act, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { Route, Routes } from 'react-router-dom';
import { afterEach, beforeEach, vi } from 'vitest';
import type { BookingDetail, BookingListItem } from '@/api/booking';
import { PnrPage } from '@/features/pnr/PnrPage';
import { FakeWebSocket } from '@/test/seatFixtures';
import { server } from '@/test/server';
import { apiUrl, renderApp, signIn } from '@/test/utils';
import { BookingPage } from './BookingPage';
import { BookingsPage } from './BookingsPage';
import { paxVariant } from './statusBadge';

const detail = {
  pnr: '4100000001',
  booking_status: 'CONFIRMED',
  train_no: '16589',
  train_name: 'Rani Chennamma Express',
  train_type: 'MAIL_EXPRESS',
  journey_date: '2026-12-01',
  class_code: 'SL',
  quota_code: 'GN',
  from_station: {
    code: 'SBC',
    name: 'KSR Bengaluru',
    departure: '21:00:00',
    arrival: null,
    day_offset: 0,
  },
  to_station: {
    code: 'UBL',
    name: 'Hubballi Jn',
    departure: null,
    arrival: '05:30:00',
    day_offset: 1,
  },
  distance_km: 410,
  pax_count: 2,
  total_fare: '1000.00',
  channel: 'WEB',
  booked_at: '2026-11-23T10:00:00Z',
  passengers: [
    {
      passenger_id: 11,
      pax_seq: 1,
      name: 'Asha Rao',
      age: 41,
      gender: 'F',
      status: 'CNF',
      booking_status: 'CNF',
      coach: 'S1',
      berth_no: 1,
      berth_type: 'LB',
      seat_label: 'S1/1',
      fare: '500.00',
    },
    {
      passenger_id: 12,
      pax_seq: 2,
      name: 'Ravi Rao',
      age: 44,
      gender: 'M',
      status: 'WL/3',
      booking_status: 'WL/3',
      coach: null,
      berth_no: null,
      berth_type: null,
      seat_label: null,
      fare: '500.00',
    },
  ],
} as unknown as BookingDetail;

beforeEach(() => {
  FakeWebSocket.reset();
  vi.stubGlobal('WebSocket', FakeWebSocket);
});
afterEach(() => vi.unstubAllGlobals());

describe('statusBadge', () => {
  it('maps passenger status text to a badge variant', () => {
    expect(['CNF', 'RAC/2', 'WL/7', 'CAN', '?', 'CNF A1/1/LB'].map(paxVariant)).toEqual([
      'CNF',
      'RAC',
      'WL',
      'CAN',
      'neutral',
      'CNF',
    ]);
  });
});

describe('BookingPage', () => {
  const page = () =>
    renderApp(
      <Routes>
        <Route path="/booking/:pnr" element={<BookingPage />} />
      </Routes>,
      { route: '/booking/4100000001' },
    );
  const mockDetail = (d = detail) =>
    server.use(http.get(apiUrl('/booking/bookings/4100000001/'), () => HttpResponse.json(d)));

  it('shows the e-ticket with passengers, berths and status badges', async () => {
    signIn();
    mockDetail();
    page();
    expect(await screen.findByRole('heading', { name: 'Booking confirmed' })).toBeInTheDocument();
    const ticket = screen.getByLabelText('E-ticket');
    expect(within(ticket).getByText('Asha Rao')).toBeInTheDocument();
    expect(within(ticket).getByText('S1/1')).toBeInTheDocument();
    expect(within(ticket).getByText('WL/3')).toBeInTheDocument();
    expect(within(ticket).getByText('21:00')).toBeInTheDocument();
    expect(await screen.findByAltText('QR code for PNR 4100000001')).toBeInTheDocument();
  });

  it('downloads the PDF through the authorised API', async () => {
    signIn();
    mockDetail();
    let asked = false;
    server.use(
      http.get(apiUrl('/booking/bookings/4100000001/ticket.pdf'), () => {
        asked = true;
        return new HttpResponse('%PDF-1.4', { headers: { 'Content-Type': 'application/pdf' } });
      }),
    );
    URL.createObjectURL = vi.fn(() => 'blob:ticket');
    URL.revokeObjectURL = vi.fn();
    const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {});
    page();
    await userEvent.click(await screen.findByRole('button', { name: /Download PDF/ }));
    await waitFor(() => expect(asked).toBe(true));
    await waitFor(() => expect(click).toHaveBeenCalled());
    click.mockRestore();
  });

  it('cancels chosen passengers after showing the refund estimate', async () => {
    signIn();
    mockDetail();
    const previews: string[] = [];
    let cancelBody: { passenger_ids: number[] } | null = null;
    server.use(
      http.get(apiUrl('/booking/bookings/4100000001/cancel-preview/'), ({ request }) => {
        const ids = new URL(request.url).searchParams.get('passenger_ids') ?? '';
        previews.push(ids);
        const rows = ids.split(',').map((id) => ({
          passenger_id: Number(id),
          pax_seq: Number(id) - 10,
          name: id === '11' ? 'Asha Rao' : 'Ravi Rao',
          status: 'CNF',
          fare: '500.00',
          cancellation_charge: '120.00',
          refund_amount: '380.00',
          rule: 'FLAT',
        }));
        return HttpResponse.json(rows);
      }),
      http.post(apiUrl('/booking/bookings/4100000001/cancel/'), async ({ request }) => {
        cancelBody = (await request.json()) as typeof cancelBody;
        return HttpResponse.json({
          pnr: '4100000001',
          booking_status: 'PARTIALLY_CANCELLED',
          passengers: [],
        });
      }),
    );
    page();
    await userEvent.click(await screen.findByRole('button', { name: 'Cancel tickets' }));
    const dialog = await screen.findByRole('dialog', { name: 'Cancel tickets' });
    expect(await within(dialog).findByText(/Estimated refund/)).toHaveTextContent('₹760');

    // untick the waitlisted passenger: only Asha is cancelled
    await userEvent.click(within(dialog).getByLabelText(/Ravi Rao/));
    await waitFor(() => expect(previews).toContain('11'));
    expect(await within(dialog).findByText(/Estimated refund/)).toHaveTextContent('₹380');
    await userEvent.click(within(dialog).getByRole('button', { name: /^Cancel 1 passenger/ }));
    await waitFor(() => expect(cancelBody).toEqual({ passenger_ids: [11] }));
    await waitFor(() =>
      expect(screen.queryByRole('dialog', { name: 'Cancel tickets' })).not.toBeInTheDocument(),
    );
  });

  it('cannot confirm without a passenger and shows server refusals', async () => {
    signIn();
    mockDetail();
    server.use(
      http.get(apiUrl('/booking/bookings/4100000001/cancel-preview/'), () => HttpResponse.json([])),
      http.post(apiUrl('/booking/bookings/4100000001/cancel/'), () =>
        HttpResponse.json(
          {
            error: {
              code: 'CHART_PREPARED',
              message: 'The chart is prepared; cancellation is closed.',
            },
          },
          { status: 409 },
        ),
      ),
    );
    page();
    await userEvent.click(await screen.findByRole('button', { name: 'Cancel tickets' }));
    const dialog = await screen.findByRole('dialog', { name: 'Cancel tickets' });
    await userEvent.click(within(dialog).getByRole('button', { name: /^Cancel 2 passengers/ }));
    expect(await screen.findByText(/chart is prepared/)).toBeInTheDocument();
    await userEvent.click(within(dialog).getByLabelText(/Asha Rao/));
    await userEvent.click(within(dialog).getByLabelText(/Ravi Rao/));
    expect(within(dialog).getByText('Choose at least one passenger.')).toBeInTheDocument();
    expect(within(dialog).getByRole('button', { name: /^Cancel\s+passengers$/ })).toBeDisabled();
  });
});

describe('BookingsPage', () => {
  const item = (over: Partial<BookingListItem> = {}): BookingListItem =>
    ({
      pnr: '4100000001',
      train_no: '16589',
      train_name: 'Rani Chennamma Express',
      journey_date: '2026-12-01',
      class_code: 'SL',
      quota_code: 'GN',
      from_station: 'SBC',
      to_station: 'UBL',
      pax_count: 2,
      booking_status: 'CONFIRMED',
      total_fare: '1000.00',
      booked_at: '2026-11-23T10:00:00Z',
      passengers: [
        { name: 'Asha Rao', status: 'CNF' },
        { name: 'Ravi Rao', status: 'WL/3' },
      ],
      ...over,
    }) as BookingListItem;

  it('lists upcoming bookings with a badge per passenger, and switches tabs', async () => {
    signIn();
    const seen: string[] = [];
    server.use(
      http.get(apiUrl('/booking/bookings/'), ({ request }) => {
        const u = new URL(request.url);
        seen.push(`${u.searchParams.get('when') ?? ''}|${u.searchParams.get('status') ?? ''}`);
        if (u.searchParams.get('status') === 'CANCELLED') {
          return HttpResponse.json({
            results: [
              item({
                pnr: '4100000009',
                booking_status: 'CANCELLED',
                passengers: [{ name: 'Old Trip', status: 'CAN' }],
              }),
            ],
          });
        }
        return HttpResponse.json({
          results: [item(), item({ pnr: '4100000008', booking_status: 'CANCELLED' })],
        });
      }),
    );
    renderApp(<BookingsPage />);
    const card = await screen.findByLabelText('PNR 4100000001');
    expect(within(card).getByText('CNF')).toBeInTheDocument();
    expect(within(card).getByText('WL/3')).toBeInTheDocument();
    // cancelled bookings never appear under Upcoming
    expect(screen.queryByLabelText('PNR 4100000008')).not.toBeInTheDocument();
    expect(within(card).getByRole('link', { name: 'View ticket 4100000001' })).toHaveAttribute(
      'href',
      '/booking/4100000001',
    );

    await userEvent.click(screen.getByRole('tab', { name: 'Cancelled' }));
    expect(await screen.findByLabelText('PNR 4100000009')).toBeInTheDocument();
    expect(seen).toContain('upcoming|');
    expect(seen).toContain('|CANCELLED');
  });

  it('shows an empty state with a booking shortcut', async () => {
    signIn();
    server.use(http.get(apiUrl('/booking/bookings/'), () => HttpResponse.json({ results: [] })));
    renderApp(<BookingsPage />);
    expect(await screen.findByText('No upcoming bookings')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Book a train' })).toBeInTheDocument();
  });

  it('refreshes and toasts when a waitlist promotion arrives on the personal socket', async () => {
    signIn();
    let status = 'WL/3';
    server.use(
      http.get(apiUrl('/booking/bookings/'), () =>
        HttpResponse.json({ results: [item({ passengers: [{ name: 'Ravi Rao', status }] })] }),
      ),
    );
    renderApp(<BookingsPage />);
    expect(await screen.findByText('WL/3')).toBeInTheDocument();
    await waitFor(() => expect(FakeWebSocket.instances.length).toBeGreaterThan(0));
    status = 'CNF';
    act(() =>
      FakeWebSocket.last.emit({
        type: 'user.event',
        event: 'WAITLIST_PROMOTED',
        payload: { pnr: '4100000001', from: 'WL/3', to: 'CNF', position: null },
        version: 5,
      }),
    );
    expect(await screen.findByText('PNR 4100000001 moved to CNF')).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByText('WL/3')).not.toBeInTheDocument());
    expect(screen.getByText('CNF')).toBeInTheDocument();
  });
});

describe('PnrPage', () => {
  it('rejects a PNR that is not 10 digits', async () => {
    renderApp(<PnrPage />);
    await userEvent.type(screen.getByLabelText('PNR number'), '12345');
    await userEvent.click(screen.getByRole('button', { name: 'Check status' }));
    expect(await screen.findByText('Enter the 10-digit PNR from your ticket')).toBeInTheDocument();
  });

  it('keeps only digits and shows the status table', async () => {
    server.use(
      http.get(apiUrl('/booking/pnr-status/4100000001/'), () =>
        HttpResponse.json([
          {
            pnr: '4100000001',
            train_no: '16589',
            train_name: 'Rani Chennamma Express',
            journey_date: '2026-12-01',
            class_code: 'SL',
            quota_code: 'GN',
            pax_seq: 1,
            name: 'A*** R**',
            age: 41,
            gender: 'F',
            booking_status: 'CNF',
            current_status: 'CNF',
          },
          {
            pnr: '4100000001',
            train_no: '16589',
            train_name: 'Rani Chennamma Express',
            journey_date: '2026-12-01',
            class_code: 'SL',
            quota_code: 'GN',
            pax_seq: 2,
            name: 'R*** R**',
            age: 44,
            gender: 'M',
            booking_status: 'WL/3',
            current_status: 'WL/1',
          },
        ]),
      ),
    );
    renderApp(<PnrPage />);
    await userEvent.type(screen.getByLabelText('PNR number'), '41-000 00001');
    expect(screen.getByLabelText('PNR number')).toHaveValue('4100000001');
    await userEvent.click(screen.getByRole('button', { name: 'Check status' }));
    const result = await screen.findByLabelText('PNR result');
    expect(within(result).getByText('A*** R**')).toBeInTheDocument();
    expect(within(result).getByText('WL/1')).toBeInTheDocument();
    expect(screen.getByTestId('location')).toHaveTextContent('/?pnr=4100000001');
  });

  it('explains an unknown PNR', async () => {
    server.use(
      http.get(apiUrl('/booking/pnr-status/4100000099/'), () =>
        HttpResponse.json(
          { error: { code: 'NOT_FOUND', message: 'PNR 4100000099 not found.' } },
          { status: 404 },
        ),
      ),
    );
    renderApp(<PnrPage />, { route: '/?pnr=4100000099' });
    expect(await screen.findByText('PNR not found')).toBeInTheDocument();
    expect(screen.getByText('PNR 4100000099 not found.')).toBeInTheDocument();
  });
});
