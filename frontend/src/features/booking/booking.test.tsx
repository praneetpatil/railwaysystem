import { act, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { Route, Routes } from 'react-router-dom';
import { afterEach, beforeEach, vi } from 'vitest';
import type { HoldStatus } from '@/api/booking';
import { FakeWebSocket } from '@/test/seatFixtures';
import { server } from '@/test/server';
import { apiUrl, renderApp, signIn } from '@/test/utils';
import { loadTravellers } from './passengers';
import { PassengersForm } from './PassengersForm';
import { PassengersPage } from './PassengersPage';
import { PaymentPage } from './PaymentPage';
import { WaitlistPage } from './WaitlistPage';

function makeHold(over: Partial<HoldStatus> = {}): HoldStatus {
  return {
    hold_id: 55,
    status: 'ACTIVE',
    expires_at: '2026-12-01T10:15:00Z',
    seconds_left: 540,
    seats: [
      { seat_id: 1, label: 'S1/1', berth_type: 'LB' },
      { seat_id: 2, label: 'S1/2', berth_type: 'MB' },
    ],
    run_id: 7,
    train_no: '16589',
    train_name: 'Rani Chennamma Express',
    journey_date: '2026-12-01',
    from_station: 'SBC',
    to_station: 'UBL',
    class_code: 'SL',
    quota_code: 'GN',
    passengers: [
      { name: 'Passenger 1', age: 30, gender: 'M', berth_preference: 'NONE', seat_id: 1 },
      { name: 'Passenger 2', age: 30, gender: 'M', berth_preference: 'NONE', seat_id: 2 },
    ],
    fare_quote: {
      pax_count: 2,
      total: '1000.00',
      per_passenger: {
        base: '400.00',
        reservation_fee: '40.00',
        superfast_charge: '45.00',
        tatkal_charge: '0.00',
        gst: '15.00',
        total: '500.00',
      },
    },
    ...over,
  } as HoldStatus;
}

const mockHold = (hold = makeHold()) =>
  server.use(http.get(apiUrl('/booking/holds/55/'), () => HttpResponse.json(hold)));

beforeEach(() => {
  FakeWebSocket.reset();
  vi.stubGlobal('WebSocket', FakeWebSocket);
});
afterEach(() => vi.unstubAllGlobals());

describe('PassengersForm', () => {
  it('validates name, age (5-125) and gender before submitting', async () => {
    const onSubmit = vi.fn();
    renderApp(<PassengersForm count={1} submitLabel="Continue" onSubmit={onSubmit} />);
    await userEvent.click(screen.getByRole('button', { name: 'Continue' }));
    expect(await screen.findByText('Enter the passenger name')).toBeInTheDocument();
    expect(screen.getByText('Enter the age in years')).toBeInTheDocument();
    expect(screen.getByText('Choose a gender')).toBeInTheDocument();

    await userEvent.type(screen.getByLabelText(/^Name/), 'R2D2');
    await userEvent.type(screen.getByLabelText(/^Age/), '4');
    await userEvent.tab();
    expect(await screen.findByText('Use letters only')).toBeInTheDocument();
    expect(screen.getByText('Age must be between 5 and 125')).toBeInTheDocument();
    await userEvent.clear(screen.getByLabelText(/^Age/));
    await userEvent.type(screen.getByLabelText(/^Age/), '126');
    await userEvent.tab();
    expect(await screen.findByText('Age must be between 5 and 125')).toBeInTheDocument();
    expect(onSubmit).not.toHaveBeenCalled();
  });

  it('submits clean passengers and saves frequent travellers when asked', async () => {
    const onSubmit = vi.fn();
    renderApp(<PassengersForm count={2} submitLabel="Continue" onSubmit={onSubmit} />);
    const names = screen.getAllByLabelText(/^Name/);
    const ages = screen.getAllByLabelText(/^Age/);
    const genders = screen.getAllByLabelText(/^Gender/);
    await userEvent.type(names[0]!, 'Asha Rao');
    await userEvent.type(ages[0]!, '41');
    await userEvent.selectOptions(genders[0]!, 'F');
    await userEvent.type(names[1]!, 'Ravi Rao');
    await userEvent.type(ages[1]!, '44');
    await userEvent.selectOptions(genders[1]!, 'M');
    await userEvent.selectOptions(screen.getAllByLabelText(/^Berth preference/)[0]!, 'LB');
    await userEvent.click(screen.getByLabelText(/Save these passengers/));
    await userEvent.click(screen.getByRole('button', { name: 'Continue' }));
    await waitFor(() => expect(onSubmit).toHaveBeenCalledTimes(1));
    expect(onSubmit).toHaveBeenCalledWith([
      { name: 'Asha Rao', age: 41, gender: 'F', berth_preference: 'LB' },
      { name: 'Ravi Rao', age: 44, gender: 'M', berth_preference: 'NONE' },
    ]);
    expect(loadTravellers().map((t) => t.name)).toEqual(['Asha Rao', 'Ravi Rao']);
  });

  it('fills a passenger from a saved traveller', async () => {
    window.localStorage.setItem(
      'railseat.travellers',
      JSON.stringify([{ name: 'Meera Nair', age: 33, gender: 'F' }]),
    );
    renderApp(<PassengersForm count={1} submitLabel="Continue" onSubmit={vi.fn()} />);
    await userEvent.click(screen.getByRole('button', { name: 'Meera Nair' }));
    expect(screen.getByLabelText(/^Name/)).toHaveValue('Meera Nair');
    expect(screen.getByLabelText(/^Age/)).toHaveValue('33');
    expect(screen.getByLabelText(/^Gender/)).toHaveValue('F');
  });
});

describe('PassengersPage', () => {
  const page = () =>
    renderApp(
      <Routes>
        <Route path="/book/:holdId/passengers" element={<PassengersPage />} />
        <Route path="/book/:holdId/pay" element={<p>Pay page</p>} />
        <Route path="/runs/:runId/seats" element={<p>Seat page</p>} />
      </Routes>,
      { route: '/book/55/passengers' },
    );

  it('shows the countdown, the fare and saves passengers before payment', async () => {
    signIn();
    mockHold();
    let body: { passengers: { name: string; age: number }[] } | null = null;
    server.use(
      http.put(apiUrl('/booking/holds/55/passengers/'), async ({ request }) => {
        body = (await request.json()) as typeof body;
        return HttpResponse.json({ passengers: [] });
      }),
    );
    page();
    expect(await screen.findByRole('timer')).toHaveTextContent(/^(8|9):\d\d$/);
    expect(screen.getByRole('complementary', { name: 'Your journey' })).toHaveTextContent(
      'S1/1, S1/2',
    );
    expect(screen.getByRole('complementary', { name: 'Your journey' })).toHaveTextContent(
      'Total₹1,000',
    );
    // placeholders are shown as empty fields
    expect(screen.getAllByLabelText(/^Name/)[0]).toHaveValue('');

    const names = screen.getAllByLabelText(/^Name/);
    const ages = screen.getAllByLabelText(/^Age/);
    const genders = screen.getAllByLabelText(/^Gender/);
    for (const [i, n] of ['Asha Rao', 'Ravi Rao'].entries()) {
      await userEvent.type(names[i]!, n);
      await userEvent.type(ages[i]!, '40');
      await userEvent.selectOptions(genders[i]!, i === 0 ? 'F' : 'M');
    }
    await userEvent.click(screen.getByRole('button', { name: 'Continue to payment' }));
    expect(await screen.findByText('Pay page')).toBeInTheDocument();
    expect(body!.passengers.map((p) => p.name)).toEqual(['Asha Rao', 'Ravi Rao']);
  });

  it('asks before releasing the hold when going back', async () => {
    signIn();
    mockHold();
    let released = false;
    server.use(
      http.delete(apiUrl('/booking/holds/55/'), () => {
        released = true;
        return new HttpResponse(null, { status: 204 });
      }),
    );
    page();
    await userEvent.click(await screen.findByRole('button', { name: /Change seats/ }));
    const dialog = await screen.findByRole('dialog', { name: 'Release your held seats?' });
    await userEvent.click(within(dialog).getByRole('button', { name: 'Keep my seats' }));
    expect(released).toBe(false);

    await userEvent.click(screen.getByRole('button', { name: /Change seats/ }));
    await userEvent.click(await screen.findByRole('button', { name: 'Release and go back' }));
    expect(await screen.findByText('Seat page')).toBeInTheDocument();
    expect(released).toBe(true);
    expect(screen.getByTestId('location').textContent).toContain('from=SBC&to=UBL&class=SL');
  });

  it('says so when the hold has expired', async () => {
    signIn();
    mockHold(makeHold({ status: 'EXPIRED', seconds_left: 0 }));
    page();
    expect(await screen.findByText('Your seat hold has expired')).toBeInTheDocument();
  });
});

describe('PaymentPage (fake gateway)', () => {
  const order = {
    payment_id: 9,
    order_id: 'order_fake_9',
    amount_paise: 100000,
    currency: 'INR',
    key_id: 'rzp_test_fake',
    prefill: { name: 'Asha', email: 'a@b.co', contact: '9876543210' },
  };
  const page = () =>
    renderApp(
      <Routes>
        <Route path="/book/:holdId/pay" element={<PaymentPage />} />
        <Route path="/booking/:pnr" element={<p>Ticket page</p>} />
        <Route path="/search" element={<p>Search page</p>} />
      </Routes>,
      { route: '/book/55/pay' },
    );

  it('creates the order, then simulates a successful payment and shows the ticket', async () => {
    signIn();
    mockHold();
    let method = '';
    server.use(
      http.post(apiUrl('/payments/order/'), async ({ request }) => {
        method = ((await request.json()) as { method: string }).method;
        return HttpResponse.json(order, { status: 201 });
      }),
      http.post(apiUrl('/payments/fake/complete/'), () =>
        HttpResponse.json({
          payment_id: 9,
          payment_status: 'SUCCESS',
          pnr: '4100000001',
          booking_status: 'CONFIRMED',
        }),
      ),
    );
    page();
    await userEvent.click(await screen.findByLabelText('Credit / debit card'));
    await userEvent.click(screen.getByRole('button', { name: /^Pay/ }));
    expect(await screen.findByRole('button', { name: 'Simulate success' })).toBeInTheDocument();
    expect(method).toBe('CARD');
    await userEvent.click(screen.getByRole('button', { name: 'Simulate success' }));
    expect(await screen.findByText('Ticket page')).toBeInTheDocument();
    expect(screen.getByTestId('location')).toHaveTextContent('/booking/4100000001');
  });

  it('shows a failure message when the payment fails', async () => {
    signIn();
    mockHold();
    server.use(
      http.post(apiUrl('/payments/order/'), () => HttpResponse.json(order, { status: 201 })),
      http.post(apiUrl('/payments/fake/complete/'), () =>
        HttpResponse.json({
          payment_id: 9,
          payment_status: 'FAILED',
          pnr: null,
          booking_status: null,
        }),
      ),
    );
    page();
    await userEvent.click(await screen.findByRole('button', { name: /^Pay/ }));
    await userEvent.click(await screen.findByRole('button', { name: 'Simulate failure' }));
    expect(await screen.findByText('Payment failed')).toBeInTheDocument();
    expect(screen.getByText(/seats were released/)).toBeInTheDocument();
  });

  it('opens the expiry dialog when the countdown reaches zero', async () => {
    signIn();
    mockHold(makeHold({ seconds_left: 0 }));
    page();
    const dialog = await screen.findByRole('dialog', { name: 'Time is up' });
    await userEvent.click(within(dialog).getByRole('button', { name: 'Search again' }));
    expect(await screen.findByText('Search page')).toBeInTheDocument();
  });

  it('follows a BOOKING_CONFIRMED event from the personal socket', async () => {
    signIn();
    mockHold();
    page();
    await screen.findByRole('button', { name: /^Pay/ });
    await waitFor(() => expect(FakeWebSocket.instances.length).toBeGreaterThan(0));
    expect(FakeWebSocket.last.url).toContain('/ws/me/?token=access-token');
    act(() =>
      FakeWebSocket.last.emit({
        type: 'user.event',
        event: 'BOOKING_CONFIRMED',
        payload: { pnr: '4100000002' },
        version: 1,
      }),
    );
    expect(await screen.findByText('Ticket page')).toBeInTheDocument();
    expect(screen.getByTestId('location')).toHaveTextContent('/booking/4100000002');
  });
});

describe('WaitlistPage', () => {
  it('books RAC / waitlist without a berth preference and opens the ticket', async () => {
    signIn();
    let body: { passengers: Record<string, unknown>[]; class_code: string } | null = null;
    server.use(
      http.post(apiUrl('/booking/waitlist/'), async ({ request }) => {
        body = (await request.json()) as typeof body;
        return HttpResponse.json(
          { pnr: '4100000003', booking_status: 'WAITLISTED' },
          { status: 201 },
        );
      }),
    );
    renderApp(
      <Routes>
        <Route path="/book/waitlist" element={<WaitlistPage />} />
        <Route path="/booking/:pnr" element={<p>Ticket page</p>} />
      </Routes>,
      { route: '/book/waitlist?run=7&from=SBC&to=UBL&class=SL&quota=GN&pax=1' },
    );
    expect(screen.queryByLabelText(/^Berth preference/)).not.toBeInTheDocument();
    await userEvent.type(screen.getByLabelText(/^Name/), 'Asha Rao');
    await userEvent.type(screen.getByLabelText(/^Age/), '41');
    await userEvent.selectOptions(screen.getByLabelText(/^Gender/), 'F');
    await userEvent.click(screen.getByRole('button', { name: 'Book RAC / waitlist' }));
    expect(await screen.findByText('Ticket page')).toBeInTheDocument();
    expect(body!.class_code).toBe('SL');
    expect(body!.passengers[0]).toMatchObject({ name: 'Asha Rao', age: 41, gender: 'F' });
  });
});
