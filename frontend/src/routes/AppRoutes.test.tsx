import { screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { makeUser, renderApp, signIn } from '@/test/utils';
import { AppRoutes } from './AppRoutes';

describe('AppRoutes', () => {
  it('shows the home page to everyone', async () => {
    renderApp(<AppRoutes />, { route: '/' });
    expect(
      await screen.findByRole('heading', { name: /Book your next train/ }),
    ).toBeInTheDocument();
  });

  it('shows a 404 page for unknown URLs', async () => {
    renderApp(<AppRoutes />, { route: '/no/such/page' });
    expect(await screen.findByText('404 - Page not found')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Go to home' })).toHaveAttribute('href', '/');
  });

  it('sends anonymous users from protected pages to the login page', async () => {
    renderApp(<AppRoutes />, { route: '/account' });
    expect(await screen.findByRole('heading', { name: 'Log in' })).toBeInTheDocument();
    expect(screen.getByTestId('location')).toHaveTextContent('/login?next=%2Faccount');
  });

  it('keeps passengers out of the admin console (403) and lets staff in', async () => {
    signIn(makeUser({ role: 'PASSENGER' }));
    const first = renderApp(<AppRoutes />, { route: '/admin' });
    expect(await screen.findByText('403 - Not allowed')).toBeInTheDocument();
    first.unmount();

    signIn(makeUser({ role: 'ADMIN', full_name: 'Admin User' }));
    renderApp(<AppRoutes />, { route: '/admin/alerts' });
    const sidebar = await screen.findByRole('complementary', { name: 'Admin navigation' });
    expect(within(sidebar).getByRole('link', { name: 'Alerts' })).toHaveAttribute(
      'aria-current',
      'page',
    );
    expect(screen.getByRole('heading', { name: 'Alerts' })).toBeInTheDocument();
  });

  it('has placeholders for the pages that come next', async () => {
    signIn(makeUser({ role: 'ADMIN' }));
    renderApp(<AppRoutes />, { route: '/admin/runs' });
    expect(await screen.findByRole('heading', { name: 'Runs & Seats' })).toBeInTheDocument();
  });

  it('switches to the dark theme from the top bar and remembers it', async () => {
    renderApp(<AppRoutes />, { route: '/' });
    await userEvent.click(await screen.findByRole('button', { name: 'Switch to dark theme' }));
    expect(document.documentElement).toHaveClass('dark');
    expect(window.localStorage.getItem('railseat.theme')).toBe('dark');
  });
});
