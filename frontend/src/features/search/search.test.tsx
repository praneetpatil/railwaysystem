import { screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { Route, Routes } from 'react-router-dom';
import type { SearchResult } from '@/api/catalog';
import { addDays, formatDuration, formatMoney, formatTime } from '@/lib/format';
import { server } from '@/test/server';
import { apiUrl, renderApp } from '@/test/utils';
import { applyFilters, bucketOf, EMPTY_FILTERS, sortResults } from './filters';
import { loadRecent, saveRecent } from './recent';
import { SearchForm } from './SearchForm';
import { SearchPage } from './SearchPage';
import { TrainCard } from './TrainCard';

function train(id: number, over: Partial<SearchResult> & { dep?: string } = {}): SearchResult {
  const { dep = '07:00:00', ...rest } = over;
  return {
    run_id: id,
    train_no: `1${String(id).padStart(4, '0')}`,
    train_name: `Express ${id}`,
    train_type: 'EXPRESS',
    journey_date: '2026-12-01',
    duration_minutes: 300,
    distance_km: 400,
    running_days: [1, 2, 3, 4, 5, 6, 7],
    from: { code: 'SBC', seq: 1, departure: dep, day_offset: 0 },
    to: { code: 'UBL', seq: 4, arrival: '13:30:00', day_offset: 0 },
    classes: [
      {
        class_code: 'SL',
        fare: '400.00',
        availability: { status: 'AVAILABLE', available: 12, rac: 0, wl: 0 },
      },
      {
        class_code: '3A',
        fare: '1100.00',
        availability: { status: 'WL', available: 0, rac: 0, wl: 7 },
      },
    ],
    ...rest,
  } as SearchResult;
}

const rows = [
  train(1, { dep: '05:00:00', duration_minutes: 400 }),
  train(2, {
    dep: '14:00:00',
    train_type: 'SUPERFAST',
    duration_minutes: 200,
    classes: [
      {
        class_code: 'SL',
        fare: '600.00',
        availability: { status: 'RAC', available: 0, rac: 3, wl: 0 },
      },
    ],
  }),
  train(3, {
    dep: '21:00:00',
    duration_minutes: 300,
    classes: [
      {
        class_code: '3A',
        fare: '900.00',
        availability: { status: 'WL', available: 0, rac: 0, wl: 2 },
      },
    ],
  }),
];

describe('filters and sorting', () => {
  it('buckets departure times', () => {
    expect(['05:59:00', '06:00:00', '12:00:00', '18:00:00'].map(bucketOf)).toEqual([
      'early',
      'morning',
      'afternoon',
      'evening',
    ]);
  });
  it('filters by time bucket, train type, class and availability', () => {
    expect(
      applyFilters(rows, { ...EMPTY_FILTERS, buckets: ['early'] }).map((r) => r.run_id),
    ).toEqual([1]);
    expect(
      applyFilters(rows, { ...EMPTY_FILTERS, trainTypes: ['SUPERFAST'] }).map((r) => r.run_id),
    ).toEqual([2]);
    expect(
      applyFilters(rows, { ...EMPTY_FILTERS, onlyAvailable: true }).map((r) => r.run_id),
    ).toEqual([1]);
    const byClass = applyFilters(rows, { ...EMPTY_FILTERS, classes: ['3A'] });
    expect(byClass.map((r) => r.run_id)).toEqual([1, 3]);
    expect(byClass[0]?.classes.map((c) => c.class_code)).toEqual(['3A']);
  });
  it('sorts by departure, duration and cheapest fare', () => {
    const ids = (k: 'departure' | 'duration' | 'fare') => sortResults(rows, k).map((r) => r.run_id);
    expect(ids('departure')).toEqual([1, 2, 3]);
    expect(ids('duration')).toEqual([2, 3, 1]);
    expect(ids('fare')).toEqual([1, 2, 3]);
  });
});

describe('format helpers', () => {
  it('formats time, duration, money and dates', () => {
    expect(formatTime('05:30:00')).toBe('05:30');
    expect(formatDuration(125)).toBe('2h 05m');
    expect(formatMoney('1234.5')).toBe('₹1,234.5');
    expect(formatMoney(null)).toBe('-');
    expect(addDays('2026-12-31', 1)).toBe('2027-01-01');
    expect(addDays('2026-03-01', -1)).toBe('2026-02-28');
  });
});

describe('recent searches', () => {
  it('keeps the latest five without duplicates', () => {
    for (const code of ['A', 'B', 'C', 'D', 'E', 'F', 'A']) {
      saveRecent({ from: code, fromName: code, to: 'Z', toName: 'Z' });
    }
    const list = loadRecent();
    expect(list).toHaveLength(5);
    expect(list[0]?.from).toBe('A');
    expect(list.filter((r) => r.from === 'A')).toHaveLength(1);
  });
});

describe('TrainCard', () => {
  it('shows times, status text and links each class to its seat map', () => {
    renderApp(<TrainCard train={rows[0]!} quota="GN" />);
    expect(screen.getByText('05:00')).toBeInTheDocument();
    expect(screen.getByText('13:30')).toBeInTheDocument();
    const sl = screen.getByRole('link', { name: /SL, Available 12, fare ₹400/ });
    expect(sl).toHaveAttribute('href', '/runs/1/seats?from=SBC&to=UBL&class=SL&quota=GN');
    expect(screen.getByRole('link', { name: /3A, WL 7/ })).toBeInTheDocument();
  });
});

describe('SearchForm', () => {
  const stations = [
    { code: 'SBC', name: 'KSR Bengaluru', city: 'Bengaluru', state: 'KA' },
    { code: 'UBL', name: 'Hubballi Jn', city: 'Hubballi', state: 'KA' },
  ];
  beforeEach(() => {
    server.use(
      http.get(apiUrl('/catalog/stations/'), ({ request }) => {
        const q = new URL(request.url).searchParams.get('q')?.toLowerCase() ?? '';
        return HttpResponse.json(
          stations.filter((s) => (s.code + s.name).toLowerCase().includes(q)),
        );
      }),
    );
  });

  it('asks for both stations before searching', async () => {
    renderApp(<SearchForm />);
    await userEvent.click(screen.getByRole('button', { name: 'Search trains' }));
    expect(await screen.findByText('Choose the boarding station')).toBeInTheDocument();
    expect(screen.getByText('Choose the destination')).toBeInTheDocument();
  });

  it('picks stations, swaps them and navigates to the results URL', async () => {
    renderApp(
      <Routes>
        <Route path="/" element={<SearchForm />} />
        <Route path="/search" element={<p>Results</p>} />
      </Routes>,
    );
    await userEvent.type(screen.getByRole('combobox', { name: 'From' }), 'sbc');
    await userEvent.click(await screen.findByRole('option', { name: /KSR Bengaluru/ }));
    await userEvent.type(screen.getByRole('combobox', { name: 'To' }), 'hub');
    await userEvent.click(await screen.findByRole('option', { name: /Hubballi/ }));
    await userEvent.click(screen.getByRole('button', { name: 'Swap stations' }));
    expect(screen.getByRole('combobox', { name: 'From' })).toHaveValue('UBL - Hubballi Jn');

    await userEvent.selectOptions(screen.getByLabelText('Class'), 'SL');
    await userEvent.click(screen.getByRole('button', { name: 'Search trains' }));
    expect(await screen.findByText('Results')).toBeInTheDocument();
    const loc = screen.getByTestId('location').textContent ?? '';
    expect(loc).toMatch(/^\/search\?from=UBL&to=SBC&date=\d{4}-\d{2}-\d{2}&class=SL&quota=GN$/);
    expect(loadRecent()[0]).toMatchObject({ from: 'UBL', to: 'SBC' });
  });
});

describe('SearchPage', () => {
  const url = '/search?from=SBC&to=UBL&date=2026-12-01&quota=GN';
  const page = () =>
    renderApp(
      <Routes>
        <Route path="/search" element={<SearchPage />} />
      </Routes>,
      { route: url },
    );

  it('shows skeletons, then the trains; filters and sort update the list', async () => {
    server.use(
      http.get(apiUrl('/catalog/trains/search/'), () => HttpResponse.json({ results: rows })),
    );
    page();
    expect(screen.getByLabelText('Loading trains')).toBeInTheDocument();
    expect(await screen.findByText('3 of 3 trains')).toBeInTheDocument();

    const results = screen.getByRole('region', { name: 'Results' });
    const names = () =>
      within(results)
        .getAllByRole('heading', { level: 3 })
        .map((h) => h.textContent);
    expect(names()[0]).toContain('Express 1');

    await userEvent.selectOptions(screen.getByLabelText('Sort by'), 'duration');
    expect(names()[0]).toContain('Express 2');

    const sidebar = screen.getByRole('complementary', { name: 'Filters' });
    await userEvent.click(within(sidebar).getByLabelText('SUPERFAST'));
    expect(await screen.findByText('1 of 3 trains')).toBeInTheDocument();
    await userEvent.click(within(sidebar).getByRole('button', { name: 'Clear filters' }));
    expect(await screen.findByText('3 of 3 trains')).toBeInTheDocument();
  });

  it('opens the filters in a drawer on small screens', async () => {
    server.use(
      http.get(apiUrl('/catalog/trains/search/'), () => HttpResponse.json({ results: rows })),
    );
    page();
    await userEvent.click(await screen.findByRole('button', { name: 'Filters' }));
    const drawer = await screen.findByRole('dialog', { name: 'Filters' });
    await userEvent.click(within(drawer).getByLabelText('Only available'));
    expect(await screen.findByText('1 of 3 trains')).toBeInTheDocument();
  });

  it('offers previous / next day when nothing runs', async () => {
    server.use(
      http.get(apiUrl('/catalog/trains/search/'), () => HttpResponse.json({ results: [] })),
    );
    page();
    expect(await screen.findByText('No trains found')).toBeInTheDocument();
    const next = screen.getByRole('link', { name: 'Next day' });
    expect(next).toHaveAttribute('href', '/search?from=SBC&to=UBL&date=2026-12-02&quota=GN');
    expect(screen.getByRole('link', { name: 'Previous day' })).toHaveAttribute(
      'href',
      expect.stringContaining('date=2026-11-30'),
    );
  });

  it('shows the server error with a retry button', async () => {
    let calls = 0;
    server.use(
      http.get(apiUrl('/catalog/trains/search/'), () => {
        calls += 1;
        return calls === 1
          ? HttpResponse.json(
              { error: { code: 'SAME_STATION', message: 'From and To stations must differ.' } },
              { status: 422 },
            )
          : HttpResponse.json({ results: rows });
      }),
    );
    page();
    expect(await screen.findByText('From and To stations must differ.')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Retry' }));
    expect(await screen.findByText('3 of 3 trains')).toBeInTheDocument();
  });
});
