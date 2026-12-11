import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { Route, Routes } from 'react-router-dom';
import { tokenStore } from '@/api/tokens';
import { THEME_KEY } from '@/lib/theme';
import { server } from '@/test/server';
import { apiUrl, makeUser, renderApp, signIn } from '@/test/utils';
import { AdminShell } from './AdminShell';
import { BookingStepper } from './BookingStepper';
import { PassengerShell } from './PassengerShell';
import { ThemeToggle } from './ThemeToggle';
import { CountdownTimer } from '@/components/ui/CountdownTimer';

describe('ThemeToggle', () => {
  it('switches the html class and remembers the choice', async () => {
    render(<ThemeToggle />);
    await userEvent.click(screen.getByRole('button', { name: 'Switch to dark theme' }));
    expect(document.documentElement).toHaveClass('dark');
    expect(window.localStorage.getItem(THEME_KEY)).toBe('dark');
    await userEvent.click(screen.getByRole('button', { name: 'Switch to light theme' }));
    expect(document.documentElement).not.toHaveClass('dark');
    expect(window.localStorage.getItem(THEME_KEY)).toBe('light');
  });
});

function passengerApp() {
  return (
    <Routes>
      <Route element={<PassengerShell />}>
        <Route index element={<p>Home content</p>} />
      </Route>
    </Routes>
  );
}

describe('PassengerShell', () => {
  it('has the logo, top navigation, bottom tab bar and the page content', async () => {
    renderApp(passengerApp());
    expect(await screen.findByText('Home content')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'RailSeat' })).toHaveAttribute('href', '/');
    const top = within(screen.getByRole('navigation', { name: 'Main' }));
    expect(top.getByRole('link', { name: 'Search' })).toHaveAttribute('href', '/search');
    expect(top.getByRole('link', { name: 'My Bookings' })).toHaveAttribute('href', '/bookings');
    expect(top.getByRole('link', { name: 'PNR Status' })).toHaveAttribute('href', '/pnr');
    const tabs = within(screen.getByRole('navigation', { name: 'Tabs' }));
    expect(tabs.getAllByRole('link').map((a) => a.textContent)).toEqual([
      'Search',
      'Bookings',
      'PNR',
      'Account',
    ]);
    expect(screen.getByRole('link', { name: 'Skip to content' })).toHaveAttribute('href', '#main');
  });

  it('offers "Log in" when signed out', async () => {
    renderApp(passengerApp());
    expect(await screen.findByRole('button', { name: 'Log in' })).toBeInTheDocument();
  });

  it('shows an avatar menu with Account and Log out when signed in', async () => {
    signIn(makeUser({ full_name: 'Asha Rao', email: 'asha@example.com' }));
    server.use(http.post(apiUrl('/auth/logout/'), () => new HttpResponse(null, { status: 205 })));
    renderApp(passengerApp());
    const avatar = await screen.findByRole('button', { name: 'Account menu for Asha Rao' });
    expect(avatar).toHaveTextContent('AR');
    expect(avatar).toHaveAttribute('aria-expanded', 'false');
    await userEvent.click(avatar);
    expect(screen.getByRole('menuitem', { name: 'Account' })).toHaveAttribute('href', '/account');
    expect(screen.queryByRole('menuitem', { name: 'Admin console' })).toBeNull();
    await userEvent.keyboard('{Escape}');
    expect(screen.queryByRole('menu')).toBeNull();

    await userEvent.click(avatar);
    await userEvent.click(screen.getByRole('menuitem', { name: 'Log out' }));
    await waitFor(() => expect(screen.getByTestId('location')).toHaveTextContent('/login'));
    expect(tokenStore.getRefresh()).toBeNull();
  });

  it('shows the Admin console link to staff', async () => {
    signIn(makeUser({ role: 'OPS', full_name: 'Ops User' }));
    renderApp(passengerApp());
    await userEvent.click(await screen.findByRole('button', { name: /Account menu/ }));
    expect(screen.getByRole('menuitem', { name: 'Admin console' })).toHaveAttribute(
      'href',
      '/admin',
    );
  });
});

describe('AdminShell', () => {
  const app = (connection?: 'connected' | 'reconnecting' | 'offline') => (
    <Routes>
      <Route path="/" element={<AdminShell {...(connection ? { connection } : {})} />}>
        <Route index element={<p>Admin content</p>} />
      </Route>
    </Routes>
  );

  it('lists the six sections and the page content', async () => {
    renderApp(app());
    const nav = within(await screen.findByRole('complementary', { name: 'Admin navigation' }));
    for (const label of [
      'Runs & Seats',
      'Strategy',
      'Live Metrics',
      'Alerts',
      'Deadlocks',
      'Invariants',
    ]) {
      expect(nav.getByRole('link', { name: label })).toBeInTheDocument();
    }
    expect(screen.getByText('Admin content')).toBeInTheDocument();
  });

  it('collapses to icons and expands again', async () => {
    renderApp(app());
    const toggle = await screen.findByRole('button', { name: 'Collapse sidebar' });
    expect(toggle).toHaveAttribute('aria-expanded', 'true');
    await userEvent.click(toggle);
    const expand = screen.getByRole('button', { name: 'Expand sidebar' });
    expect(expand).toHaveAttribute('aria-expanded', 'false');
    // labels move to aria-label / title so icon-only links stay accessible
    expect(screen.getByRole('link', { name: 'Alerts' })).toHaveAttribute('title', 'Alerts');
    expect(screen.queryByText('RailSeat Admin')).toBeNull();
    await userEvent.click(expand);
    expect(screen.getByText('RailSeat Admin')).toBeInTheDocument();
  });

  it('shows the environment badge and the connection dot', async () => {
    renderApp(app('reconnecting'));
    expect(await screen.findByLabelText('Environment DEV')).toHaveTextContent('DEV');
    expect(screen.getByRole('status')).toHaveAttribute('data-status', 'reconnecting');
  });

  it('defaults to offline', async () => {
    renderApp(app());
    expect(await screen.findByText('Offline')).toBeInTheDocument();
  });
});

describe('BookingStepper', () => {
  it('shows the four booking steps and the current one', () => {
    render(<BookingStepper current={2} />);
    const items = screen.getAllByRole('listitem');
    expect(items.map((i) => i.getAttribute('aria-current'))).toEqual([null, null, 'step', null]);
    for (const label of ['Select seats', 'Passengers', 'Pay', 'Ticket']) {
      expect(screen.getByText(label)).toBeInTheDocument();
    }
  });

  it('keeps the countdown in the bar', () => {
    render(
      <BookingStepper
        current={1}
        timer={<CountdownTimer expiresAt={new Date(Date.now() + 600_000)} />}
      />,
    );
    expect(screen.getByRole('timer')).toBeInTheDocument();
  });
});
