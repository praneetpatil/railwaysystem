import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { Route, Routes } from 'react-router-dom';
import { afterEach, beforeEach, vi } from 'vitest';
import { AppRoutes } from '@/routes/AppRoutes';
import { berth, FakeWebSocket, seatMap } from '@/test/seatFixtures';
import { server } from '@/test/server';
import { apiUrl, makeUser, renderApp, signIn } from '@/test/utils';
import { AlertsPage } from './AlertsPage';
import { DeadlocksPage } from './DeadlocksPage';
import { InvariantsPage } from './InvariantsPage';
import { MetricsPage, POLL_MS, toPoints } from './MetricsPage';
import { RunDetailPage } from './RunDetailPage';
import { RunsPage } from './RunsPage';
import { StrategyPage } from './StrategyPage';

const admin = () => signIn(makeUser({ role: 'ADMIN', full_name: 'Admin User' }));
const ops = () => signIn(makeUser({ role: 'OPS', full_name: 'Ops User' }));

beforeEach(() => {
  FakeWebSocket.reset();
  vi.stubGlobal('WebSocket', FakeWebSocket);
});
afterEach(() => vi.unstubAllGlobals());

const run = (id: number, status = 'OPEN') => ({
  run_id: id,
  train_no: '16589',
  train_name: 'Rani Chennamma Express',
  journey_date: '2026-12-01',
  run_status: status,
  booking_opens_at: '2026-10-01T00:00:00Z',
  chart_prepared: false,
});
const page = <T,>(results: T[]) => ({ count: results.length, next: null, previous: null, results });

describe('RunsPage', () => {
  it('lists runs, filters by status and lets an admin open a scheduled run', async () => {
    admin();
    const asked: string[] = [];
    let opened = 0;
    server.use(
      http.get(apiUrl('/inventory/admin/runs/'), ({ request }) => {
        const st = new URL(request.url).searchParams.get('status') ?? '';
        asked.push(st);
        return HttpResponse.json(
          page(st === 'SCHEDULED' ? [run(2, 'SCHEDULED')] : [run(1), run(2, 'SCHEDULED')]),
        );
      }),
      http.post(apiUrl('/inventory/admin/runs/2/open/'), () => {
        opened += 1;
        return HttpResponse.json(run(2));
      }),
    );
    renderApp(<RunsPage />);
    expect(await screen.findByRole('link', { name: 'Seats of run 1' })).toHaveAttribute(
      'href',
      '/admin/runs/1?train=16589',
    );
    await userEvent.selectOptions(screen.getByLabelText('Status'), 'SCHEDULED');
    await waitFor(() => expect(asked).toContain('SCHEDULED'));
    await waitFor(() => expect(screen.queryByRole('link', { name: 'Seats of run 1' })).toBeNull());
    await userEvent.click(await screen.findByRole('button', { name: 'Open run 2' }));
    await waitFor(() => expect(opened).toBe(1));
    expect(await screen.findByText('Run 2 is open for booking')).toBeInTheDocument();
  });

  it('hides the Open run action from ops users', async () => {
    ops();
    server.use(
      http.get(apiUrl('/inventory/admin/runs/'), () =>
        HttpResponse.json(page([run(2, 'SCHEDULED')])),
      ),
    );
    renderApp(<RunsPage />);
    expect(await screen.findByRole('link', { name: 'Seats of run 2' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Open run 2' })).not.toBeInTheDocument();
  });
});

describe('RunDetailPage (block / unblock)', () => {
  const setup = (blockedSeat = false) => {
    server.use(
      http.get(apiUrl('/catalog/trains/16589/'), () =>
        HttpResponse.json({
          route: [
            { stop_seq: 1, station_code: 'SBC', station_name: 'KSR Bengaluru' },
            { stop_seq: 2, station_code: 'UBL', station_name: 'Hubballi Jn' },
          ],
        }),
      ),
      http.get(apiUrl('/inventory/runs/7/coaches/'), () =>
        HttpResponse.json([
          { run_coach_id: 70, coach_label: 'S1', class_code: 'SL', available_count: 3 },
        ]),
      ),
      http.get(apiUrl('/inventory/runs/7/coaches/70/seatmap/'), () =>
        HttpResponse.json(
          seatMap({
            berths: [
              berth(1),
              berth(2),
              berth(3, { status: blockedSeat ? 'BLOCKED' : 'AVAILABLE' }),
              berth(4, { status: 'BOOKED' }),
            ],
          }),
        ),
      ),
    );
    return renderApp(
      <Routes>
        <Route path="/admin/runs/:runId" element={<RunDetailPage />} />
      </Routes>,
      { route: '/admin/runs/7?train=16589' },
    );
  };

  const berthBtn = (n: number, state: string) =>
    screen.findByRole('button', { name: new RegExp(`berth ${n},.*${state}`, 'i') });

  it('needs a reason, then blocks the chosen available berths', async () => {
    admin();
    const bodies: { seat_ids: number[]; reason: string }[] = [];
    setup();
    server.use(
      http.post(apiUrl('/inventory/admin/runs/7/seats/block/'), async ({ request }) => {
        bodies.push((await request.json()) as never);
        return HttpResponse.json({ changed: 2 });
      }),
    );
    await userEvent.click(await berthBtn(1, 'available'));
    await userEvent.click(await berthBtn(2, 'available'));
    expect(screen.getByText(/2 selected: 2 available, 0 blocked/)).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: 'Block 2 berths' }));
    expect(await screen.findByText('Give a reason (at least 3 characters)')).toBeInTheDocument();
    expect(bodies).toHaveLength(0);

    await userEvent.type(screen.getByLabelText('Reason'), 'Maintenance');
    await userEvent.click(screen.getByRole('button', { name: 'Block 2 berths' }));
    await waitFor(() => expect(bodies).toEqual([{ seat_ids: [1, 2], reason: 'Maintenance' }]));
    expect(await screen.findByText('2 berths blocked')).toBeInTheDocument();
  });

  it('unblocks selected blocked berths', async () => {
    admin();
    const bodies: { seat_ids: number[]; reason: string }[] = [];
    setup(true);
    server.use(
      http.post(apiUrl('/inventory/admin/runs/7/seats/unblock/'), async ({ request }) => {
        bodies.push((await request.json()) as never);
        return HttpResponse.json({ changed: 1 });
      }),
    );
    await userEvent.click(await berthBtn(3, 'not bookable'));
    expect(screen.getByText(/1 selected: 0 available, 1 blocked/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Block 0 berths' })).toBeDisabled();
    await userEvent.type(screen.getByLabelText('Reason'), 'Repaired');
    await userEvent.click(screen.getByRole('button', { name: 'Unblock 1 berth' }));
    await waitFor(() => expect(bodies).toEqual([{ seat_ids: [3], reason: 'Repaired' }]));
  });

  it('is read-only for ops users', async () => {
    ops();
    setup();
    await userEvent.click(await berthBtn(1, 'available'));
    expect(screen.getByText('Only admins can block or unblock berths.')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /^Block/ })).not.toBeInTheDocument();
  });
});

describe('StrategyPage', () => {
  const state = { strategy: 'GLOBAL', isolation: 'READ_COMMITTED' };
  beforeEach(() => {
    state.strategy = 'GLOBAL';
    state.isolation = 'READ_COMMITTED';
    server.use(
      http.get(apiUrl('/concurrency/config/'), () => HttpResponse.json(state)),
      http.put(apiUrl('/concurrency/config/'), async ({ request }) => {
        Object.assign(state, await request.json());
        return HttpResponse.json(state);
      }),
    );
  });

  it('shows the four strategies and switches after a confirmation', async () => {
    admin();
    renderApp(<StrategyPage />);
    expect(await screen.findByRole('radio', { name: /Global lock/ })).toBeChecked();
    expect(screen.getAllByRole('radio')).toHaveLength(4);
    expect(screen.getByRole('button', { name: 'Apply changes' })).toBeDisabled();

    await userEvent.click(screen.getByRole('radio', { name: /Optimistic versioning/ }));
    await userEvent.selectOptions(screen.getByLabelText('Isolation level'), 'SERIALIZABLE');
    await userEvent.click(screen.getByRole('button', { name: 'Apply changes' }));
    const dialog = await screen.findByRole('dialog', { name: 'Switch concurrency strategy?' });
    expect(state.strategy).toBe('GLOBAL'); // nothing is sent before confirming
    await userEvent.click(within(dialog).getByRole('button', { name: 'Switch now' }));
    await waitFor(() =>
      expect(state).toEqual({ strategy: 'OPTIMISTIC', isolation: 'SERIALIZABLE' }),
    );
    expect(await screen.findByText('Now using OPTIMISTIC at SERIALIZABLE')).toBeInTheDocument();
  });

  it('lets ops users look but not change', async () => {
    ops();
    renderApp(<StrategyPage />);
    expect(await screen.findByRole('radio', { name: /Global lock/ })).toBeDisabled();
    expect(screen.getByText('Only admins can change the strategy.')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Apply changes' })).not.toBeInTheDocument();
  });

  it('shows a refusal from the server', async () => {
    admin();
    server.use(
      http.put(apiUrl('/concurrency/config/'), () =>
        HttpResponse.json(
          { error: { code: 'FORBIDDEN', message: 'Only admins may do this.' } },
          { status: 403 },
        ),
      ),
    );
    renderApp(<StrategyPage />);
    await userEvent.click(await screen.findByRole('radio', { name: /Fine-grained/ }));
    await userEvent.click(screen.getByRole('button', { name: 'Apply changes' }));
    await userEvent.click(await screen.findByRole('button', { name: 'Switch now' }));
    expect(await screen.findByText('Only admins may do this.')).toBeInTheDocument();
  });
});

describe('MetricsPage', () => {
  const summary = (over: Record<string, unknown> = {}) => ({
    window_minutes: 15,
    strategy: 'FINE_GRAINED',
    isolation: 'READ_COMMITTED',
    throughput_tps: 42.5,
    latency_p95_ms: 88.4,
    commits: 380,
    aborts: 20,
    abort_rate: 0.05,
    deadlocks: 3,
    active_holds: 12,
    wl_backlog: 0,
    open_alerts: {},
    open_violations: 0,
    latest_snapshot_id: 9,
    ...over,
  });
  const snap = (id: number) => ({
    snapshot_id: id,
    captured_at: `2026-11-23T10:00:0${id}Z`,
    throughput_tps: String(10 + id),
    latency_p50_ms: '20.0',
    latency_p95_ms: '80.0',
    latency_p99_ms: '120.0',
    avg_lock_wait_ms: '1.0',
    active_holds: 3,
    queue_depth: 0,
    commits: 10 * id,
    aborts: id,
    deadlocks: 0,
    active_threads: 4,
  });

  it('shows the key numbers, the active strategy and the charts', async () => {
    admin();
    server.use(
      http.get(apiUrl('/monitoring/summary/'), () => HttpResponse.json(summary())),
      http.get(apiUrl('/monitoring/snapshots/'), () => HttpResponse.json([snap(1), snap(2)])),
    );
    renderApp(<MetricsPage />);
    const stats = await screen.findByRole('region', { name: 'Key numbers' });
    expect(within(stats).getByText('42.5')).toBeInTheDocument();
    expect(within(stats).getByText('88 ms')).toBeInTheDocument();
    expect(within(stats).getByText('5.0%')).toBeInTheDocument();
    expect(within(stats).getByText('12')).toBeInTheDocument();
    expect(within(stats).getByText('0.20')).toBeInTheDocument(); // 3 deadlocks / 15 min
    expect(screen.getByText('FINE_GRAINED')).toBeInTheDocument();
    expect(
      await screen.findByRole('img', { name: 'Throughput (TPS) over time' }),
    ).toBeInTheDocument();
    expect(screen.getByRole('img', { name: 'Latency (ms) over time' })).toBeInTheDocument();
  });

  it('says so when there are no snapshots yet', async () => {
    admin();
    server.use(
      http.get(apiUrl('/monitoring/summary/'), () =>
        HttpResponse.json(summary({ latency_p95_ms: null })),
      ),
      http.get(apiUrl('/monitoring/snapshots/'), () => HttpResponse.json([])),
    );
    renderApp(<MetricsPage />);
    expect(await screen.findByText(/No metric snapshots yet/)).toBeInTheDocument();
    expect(screen.getByText('-')).toBeInTheDocument();
  });

  it('polls every 5 seconds', async () => {
    admin();
    let calls = 0;
    server.use(
      http.get(apiUrl('/monitoring/summary/'), () => {
        calls += 1;
        return HttpResponse.json(summary());
      }),
      http.get(apiUrl('/monitoring/snapshots/'), () => HttpResponse.json([])),
    );
    renderApp(<MetricsPage />);
    await screen.findByRole('region', { name: 'Key numbers' });
    const first = calls;
    expect(POLL_MS).toBe(5000);
    await waitFor(() => expect(calls).toBeGreaterThan(first), { timeout: 8000 });
  }, 12000);

  it('turns snapshots into chart points with numbers', () => {
    const [p] = toPoints([snap(1) as never]);
    expect(p).toMatchObject({ tps: 11, p50: 20, p95: 80, p99: 120, commits: 10, aborts: 1 });
  });
});

describe('strategy switch is visible on the metrics page (ADMIN)', () => {
  it('changes the strategy and then shows it under Live metrics', async () => {
    admin();
    const state = { strategy: 'GLOBAL', isolation: 'READ_COMMITTED' };
    server.use(
      http.get(apiUrl('/concurrency/config/'), () => HttpResponse.json(state)),
      http.put(apiUrl('/concurrency/config/'), async ({ request }) => {
        Object.assign(state, await request.json());
        return HttpResponse.json(state);
      }),
      http.get(apiUrl('/monitoring/summary/'), () =>
        HttpResponse.json({
          window_minutes: 15,
          ...state,
          throughput_tps: 1,
          latency_p95_ms: 10,
          commits: 1,
          aborts: 0,
          abort_rate: 0,
          deadlocks: 0,
          active_holds: 0,
          wl_backlog: 0,
          open_alerts: {},
          open_violations: 0,
          latest_snapshot_id: 1,
        }),
      ),
      http.get(apiUrl('/monitoring/snapshots/'), () => HttpResponse.json([])),
    );
    renderApp(<AppRoutes />, { route: '/admin/strategy' });
    await userEvent.click(await screen.findByRole('radio', { name: /Pessimistic 2PL/ }));
    await userEvent.click(screen.getByRole('button', { name: 'Apply changes' }));
    await userEvent.click(await screen.findByRole('button', { name: 'Switch now' }));
    await screen.findByText('Now using PESSIMISTIC_2PL at READ_COMMITTED');

    const sidebar = screen.getByRole('complementary', { name: 'Admin navigation' });
    await userEvent.click(within(sidebar).getByRole('link', { name: 'Live Metrics' }));
    expect(await screen.findByRole('heading', { name: 'Live metrics' })).toBeInTheDocument();
    expect(await screen.findByText('PESSIMISTIC_2PL')).toBeInTheDocument();
  });
});

describe('AlertsPage', () => {
  const alert = (id: number, over: Record<string, unknown> = {}) => ({
    alert_id: id,
    severity: 'CRITICAL',
    source: 'INVARIANT',
    message: `Double booking on run ${id}`,
    ref_id: null,
    raised_at: '2026-11-23T10:00:00Z',
    acknowledged_by_email: null,
    acknowledged_at: null,
    ...over,
  });

  it('lists alerts with severity and acknowledges one', async () => {
    ops();
    const acked: number[] = [];
    const seen: string[] = [];
    server.use(
      http.get(apiUrl('/monitoring/alerts/'), ({ request }) => {
        seen.push(new URL(request.url).searchParams.get('open') ?? '');
        return HttpResponse.json(
          page([
            alert(1),
            alert(2, {
              severity: 'INFO',
              source: 'SYSTEM',
              message: 'All clear',
              acknowledged_at: '2026-11-23T11:00:00Z',
              acknowledged_by_email: 'ops@rail.test',
            }),
          ]),
        );
      }),
      http.post(apiUrl('/monitoring/alerts/1/ack/'), () => {
        acked.push(1);
        return HttpResponse.json(alert(1, { acknowledged_at: '2026-11-23T12:00:00Z' }));
      }),
    );
    renderApp(<AlertsPage />);
    expect(await screen.findByText('Double booking on run 1')).toBeInTheDocument();
    expect(screen.getByText('CRITICAL')).toBeInTheDocument();
    expect(screen.getByText(/Acknowledged by ops@rail.test/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Acknowledge alert 2' })).not.toBeInTheDocument();
    expect(seen[0]).toBe('true');

    await userEvent.click(screen.getByRole('button', { name: 'Acknowledge alert 1' }));
    await waitFor(() => expect(acked).toEqual([1]));
    expect(await screen.findByText('Alert acknowledged')).toBeInTheDocument();

    await userEvent.click(screen.getByLabelText('Only unacknowledged alerts'));
    await waitFor(() => expect(seen).toContain(''));
  });

  it('shows an empty state', async () => {
    ops();
    server.use(http.get(apiUrl('/monitoring/alerts/'), () => HttpResponse.json(page([]))));
    renderApp(<AlertsPage />);
    expect(await screen.findByText('No open alerts')).toBeInTheDocument();
  });
});

describe('InvariantsPage', () => {
  it('shows a big green "0 violations" when everything is fine, and runs the check', async () => {
    ops();
    let runs = 0;
    server.use(
      http.get(apiUrl('/monitoring/invariants/'), () => HttpResponse.json(page([]))),
      http.post(apiUrl('/monitoring/invariants/run/'), () => {
        runs += 1;
        return HttpResponse.json({ found: 0, new: 0, alerts: 0, resolved: 0 });
      }),
    );
    renderApp(<InvariantsPage />);
    expect(await screen.findByText('0 violations')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Run now' }));
    await waitFor(() => expect(runs).toBe(1));
    expect(await screen.findByText('All checks passed')).toBeInTheDocument();
  });

  it('lists open violations with their details', async () => {
    ops();
    server.use(
      http.get(apiUrl('/monitoring/invariants/'), () =>
        HttpResponse.json(
          page([
            {
              violation_id: 5,
              invariant_code: 'DOUBLE_BOOKING',
              run_id: 3,
              details: { seat_id: 9 },
              detected_at: '2026-11-23T10:00:00Z',
              resolved: false,
            },
          ]),
        ),
      ),
    );
    renderApp(<InvariantsPage />);
    expect(await screen.findByText('1 open violation')).toBeInTheDocument();
    expect(screen.getByText('DOUBLE_BOOKING')).toBeInTheDocument();
    expect(screen.getByText(/"seat_id": 9/)).toBeInTheDocument();
    expect(screen.queryByText('0 violations')).not.toBeInTheDocument();
  });
});

describe('DeadlocksPage', () => {
  const TXN_A = '3f2b8c1e-1111-4222-8333-444455556666';
  const TXN_B = '9a8b7c6d-1111-4222-8333-444455556666';

  it('expands a deadlock to show the txn -> resource chain', async () => {
    ops();
    server.use(
      http.get(apiUrl('/concurrency/deadlocks/'), () =>
        HttpResponse.json(
          page([
            {
              deadlock_id: 4,
              detected_by: 'APP_WAIT_FOR_GRAPH',
              cycle_txns: [TXN_A, TXN_B],
              cycle_resources: ['seat:1:1', 'seat:2:1'],
              victim_txn_id: TXN_A,
              victim_retried: true,
              detected_at: '2026-11-23T10:00:00Z',
            },
          ]),
        ),
      ),
      http.get(apiUrl('/concurrency/lock-events/'), () => HttpResponse.json(page([]))),
    );
    renderApp(<DeadlocksPage />);
    await userEvent.click(await screen.findByText('#4'));
    const chain = await screen.findByRole('list', { name: 'Deadlock cycle' });
    expect(within(chain).getAllByRole('listitem')).toHaveLength(2);
    expect(chain).toHaveTextContent(/txn 3f2b8c1e\s*waits for\s*seat:1:1\s*txn 9a8b7c6d/);
    expect(chain).toHaveTextContent(/txn 9a8b7c6d\s*waits for\s*seat:2:1\s*txn 3f2b8c1e/);
    expect(screen.getByText('victim retried')).toBeInTheDocument();
  });

  it('searches lock events by transaction id and rejects a malformed id', async () => {
    ops();
    const asked: (string | null)[] = [];
    server.use(
      http.get(apiUrl('/concurrency/deadlocks/'), () => HttpResponse.json(page([]))),
      http.get(apiUrl('/concurrency/lock-events/'), ({ request }) => {
        asked.push(new URL(request.url).searchParams.get('txn_id'));
        return HttpResponse.json(
          page([
            {
              lock_event_id: 1,
              txn_id: TXN_A,
              resource_key: 'seat:1:1',
              event_type: 'TIMEOUT',
              wait_ms: 3000,
              thread_name: 't1',
              event_at: '2026-11-23T10:00:00Z',
            },
          ]),
        );
      }),
    );
    renderApp(<DeadlocksPage />);
    expect(await screen.findByText('No deadlocks recorded')).toBeInTheDocument();
    expect(await screen.findByText('seat:1:1')).toBeInTheDocument();

    await userEvent.type(screen.getByLabelText('Transaction id'), 'not-a-uuid');
    await userEvent.click(screen.getByRole('button', { name: 'Search' }));
    expect(await screen.findByText(/A transaction id looks like/)).toBeInTheDocument();

    await userEvent.clear(screen.getByLabelText('Transaction id'));
    await userEvent.type(screen.getByLabelText('Transaction id'), TXN_A);
    await userEvent.click(screen.getByRole('button', { name: 'Search' }));
    await waitFor(() => expect(asked).toContain(TXN_A));
  });
});
