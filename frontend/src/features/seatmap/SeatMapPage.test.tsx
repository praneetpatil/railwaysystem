import { act, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { Route, Routes } from 'react-router-dom';
import { afterEach, beforeEach, vi } from 'vitest';
import { berth, FakeWebSocket, seatMap, update } from '@/test/seatFixtures';
import { server } from '@/test/server';
import { apiUrl, renderApp, signIn } from '@/test/utils';
import { SeatMapPage } from './SeatMapPage';

const ROUTE = '/runs/7/seats?from=SBC&to=UBL&class=SL&quota=GN';

function page() {
  return renderApp(
    <Routes>
      <Route path="/runs/:runId/seats" element={<SeatMapPage />} />
      <Route path="/book/:holdId/passengers" element={<p>Passengers page</p>} />
      <Route path="/login" element={<p>Login page</p>} />
    </Routes>,
    { route: ROUTE },
  );
}

function mockCatalog(map = seatMap()) {
  server.use(
    http.get(apiUrl('/inventory/runs/7/coaches/'), () =>
      HttpResponse.json([
        { run_coach_id: 70, coach_label: 'S1', class_code: 'SL', available_count: 4 },
      ]),
    ),
    http.get(apiUrl('/inventory/runs/7/coaches/70/seatmap/'), () => HttpResponse.json(map)),
  );
}

const berthButton = (n: number, state: string) =>
  screen.findByRole('button', { name: new RegExp(`berth ${n},.*${state}`, 'i') });

const hold = {
  hold_id: 55,
  expires_at: '2026-12-01T10:15:00Z',
  seats: [],
  passengers: [],
  fare_quote: { pax_count: 1, total: '500.00', per_passenger: {} },
};

beforeEach(() => {
  FakeWebSocket.reset();
  vi.stubGlobal('WebSocket', FakeWebSocket);
});
afterEach(() => vi.unstubAllGlobals());

describe('SeatMapPage', () => {
  it('draws the coach, the legend and limits selection to the passenger count', async () => {
    signIn();
    mockCatalog();
    page();
    expect(await screen.findByRole('tab', { name: 'S1 (4)', selected: true })).toBeInTheDocument();
    expect(screen.getByRole('list', { name: 'Seat legend' })).toBeInTheDocument();

    await userEvent.click(await berthButton(1, 'available'));
    expect(await berthButton(1, 'selected')).toHaveAttribute('aria-pressed', 'true');
    // one passenger: a second berth is refused
    await userEvent.click(await berthButton(2, 'available'));
    expect(await screen.findByText(/You are booking for 1/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Hold seats' })).toBeEnabled();

    await userEvent.click(screen.getByRole('button', { name: 'More passengers' }));
    await userEvent.click(await berthButton(2, 'available'));
    expect(screen.getByText('2 of 2 selected')).toBeInTheDocument();
  });

  it('holds optimistically, then rolls back and names the berth on 409 SEAT_TAKEN', async () => {
    signIn();
    let gate!: () => void;
    const wait = new Promise<void>((r) => (gate = r));
    let seatMapCalls = 0;
    server.use(
      http.get(apiUrl('/inventory/runs/7/coaches/'), () =>
        HttpResponse.json([
          { run_coach_id: 70, coach_label: 'S1', class_code: 'SL', available_count: 4 },
        ]),
      ),
      http.get(apiUrl('/inventory/runs/7/coaches/70/seatmap/'), () => {
        seatMapCalls += 1;
        // after the failed hold the server shows berth 1 as booked
        return HttpResponse.json(
          seatMapCalls === 1
            ? seatMap()
            : seatMap({
                berths: [berth(1, { status: 'BOOKED' }), berth(2), berth(3), berth(4)],
              }),
        );
      }),
      http.post(apiUrl('/booking/holds/'), async ({ request }) => {
        expect(request.headers.get('Idempotency-Key')).toMatch(/^[0-9a-f-]{36}$/);
        const body = (await request.json()) as { seat_ids: number[]; passengers: unknown[] };
        expect(body.seat_ids).toEqual([1, 2]);
        expect(body.passengers).toHaveLength(2);
        await wait;
        return HttpResponse.json(
          { error: { code: 'SEAT_TAKEN', message: 'taken', details: { seat_ids: [1] } } },
          { status: 409 },
        );
      }),
    );
    page();
    await userEvent.click(await screen.findByRole('button', { name: 'More passengers' }));
    await userEvent.click(await berthButton(1, 'available'));
    await userEvent.click(await berthButton(2, 'available'));
    await userEvent.click(screen.getByRole('button', { name: 'Hold seats' }));

    // optimistic: both berths show as on hold at once
    expect(await berthButton(1, 'on hold')).toBeInTheDocument();
    expect(await berthButton(2, 'on hold')).toBeInTheDocument();

    gate();
    // rolled back: berth 1 is taken (named in a toast), berth 2 is free and still selected
    expect(
      await screen.findByText('Berth 1 was just taken by another passenger'),
    ).toBeInTheDocument();
    expect(await berthButton(1, 'booked')).toBeInTheDocument();
    expect(await berthButton(2, 'selected')).toBeInTheDocument();
    expect(screen.queryByText('Passengers page')).not.toBeInTheDocument();
  });

  it('goes to the passengers page when the hold succeeds', async () => {
    signIn();
    mockCatalog();
    server.use(
      http.post(apiUrl('/booking/holds/'), () => HttpResponse.json(hold, { status: 201 })),
    );
    page();
    await userEvent.click(await berthButton(3, 'available'));
    await userEvent.click(screen.getByRole('button', { name: 'Hold seats' }));
    expect(await screen.findByText('Passengers page')).toBeInTheDocument();
    expect(screen.getByTestId('location')).toHaveTextContent('/book/55/passengers');
  });

  it('auto-allocates without choosing berths', async () => {
    signIn();
    mockCatalog();
    let body: { auto_allocate?: boolean; seat_ids?: number[] } = {};
    server.use(
      http.post(apiUrl('/booking/holds/'), async ({ request }) => {
        body = (await request.json()) as typeof body;
        return HttpResponse.json(hold, { status: 201 });
      }),
    );
    page();
    await userEvent.click(await screen.findByLabelText('Auto-allocate for me'));
    await userEvent.click(screen.getByRole('button', { name: 'Auto-allocate and hold' }));
    expect(await screen.findByText('Passengers page')).toBeInTheDocument();
    expect(body).toMatchObject({ auto_allocate: true });
    expect(body.seat_ids).toBeUndefined();
  });

  it('offers RAC / waitlist with the current numbers on 409 NO_SEATS', async () => {
    signIn();
    mockCatalog();
    server.use(
      http.post(apiUrl('/booking/holds/'), () =>
        HttpResponse.json(
          {
            error: {
              code: 'NO_SEATS',
              message: 'none',
              details: { status: 'RAC', rac: 3, wl: 40 },
            },
          },
          { status: 409 },
        ),
      ),
    );
    page();
    await userEvent.click(await screen.findByLabelText('Auto-allocate for me'));
    await userEvent.click(screen.getByRole('button', { name: 'Auto-allocate and hold' }));
    const dialog = await screen.findByRole('dialog', { name: 'No confirmed berths left' });
    expect(dialog).toHaveTextContent('RAC seats left: 3');
    expect(dialog).toHaveTextContent('waitlist places left: 40');
    expect(screen.getByRole('link', { name: 'Book RAC / waitlist' })).toHaveAttribute(
      'href',
      expect.stringContaining('/book/waitlist?run=7'),
    );
  });

  it('deselects a berth that another passenger just took and says so', async () => {
    signIn();
    mockCatalog();
    page();
    await userEvent.click(await berthButton(1, 'available'));
    await waitFor(() => expect(FakeWebSocket.instances.length).toBeGreaterThan(0));
    act(() => {
      FakeWebSocket.last.open();
      FakeWebSocket.last.emit(update(1, 'HELD'));
    });
    expect(
      await screen.findByText('Berth 1 was just taken by another passenger'),
    ).toBeInTheDocument();
    expect(await berthButton(1, 'on hold')).toBeInTheDocument();
    expect(screen.getByText('0 of 1 selected')).toBeInTheDocument();
  });

  it('shows live changes from the socket and the Live status', async () => {
    mockCatalog();
    page();
    await berthButton(4, 'available');
    await waitFor(() => expect(FakeWebSocket.instances.length).toBeGreaterThan(0));
    act(() => FakeWebSocket.last.open());
    expect(await screen.findByText('Live')).toBeInTheDocument();
    act(() => FakeWebSocket.last.emit(update(4, 'BOOKED')));
    expect(await berthButton(4, 'booked')).toBeInTheDocument();
  });

  it('sends signed-out visitors to log in when they try to hold', async () => {
    mockCatalog();
    page();
    await userEvent.click(await berthButton(1, 'available'));
    await userEvent.click(screen.getByRole('button', { name: 'Hold seats' }));
    expect(await screen.findByText('Login page')).toBeInTheDocument();
    expect(screen.getByTestId('location').textContent).toMatch(
      /^\/login\?next=%2Fruns%2F7%2Fseats/,
    );
  });

  it('moves between berths with the arrow keys', async () => {
    mockCatalog();
    page();
    const first = await berthButton(1, 'available');
    first.focus();
    await userEvent.keyboard('{ArrowRight}');
    expect(await berthButton(2, 'available')).toHaveFocus();
    await userEvent.keyboard('{End}');
    expect(await berthButton(4, 'available')).toHaveFocus();
    await userEvent.keyboard('{Home}');
    expect(first).toHaveFocus();
  });
});
