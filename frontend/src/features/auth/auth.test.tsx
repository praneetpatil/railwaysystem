import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { Route, Routes } from 'react-router-dom';
import { setAuthFailureHandler } from '@/api/client';
import { tokenStore } from '@/api/tokens';
import { server } from '@/test/server';
import { apiUrl, makeUser, renderApp, signIn } from '@/test/utils';
import { RequireAuth, RequireRole } from './guards';
import { useAuth } from './useAuth';

function Probe() {
  const { status, user, login, logout, hasRole } = useAuth();
  return (
    <div>
      <p data-testid="status">{status}</p>
      <p data-testid="email">{user?.email ?? '-'}</p>
      <p data-testid="is-admin">{String(hasRole('ADMIN'))}</p>
      <button onClick={() => void login(' P1@Rail.test ', 'Pass@123')}>login</button>
      <button onClick={() => void logout()}>logout</button>
    </div>
  );
}

describe('AuthProvider', () => {
  it('starts anonymous when there is no stored session', async () => {
    renderApp(<Probe />);
    await waitFor(() => expect(screen.getByTestId('status')).toHaveTextContent('anonymous'));
  });

  it('restores the session from the stored refresh token', async () => {
    signIn(makeUser({ email: 'asha@example.com', role: 'ADMIN' }));
    renderApp(<Probe />);
    expect(screen.getByTestId('status')).toHaveTextContent('loading');
    await waitFor(() => expect(screen.getByTestId('status')).toHaveTextContent('authenticated'));
    expect(screen.getByTestId('email')).toHaveTextContent('asha@example.com');
    expect(screen.getByTestId('is-admin')).toHaveTextContent('true');
  });

  it('restores through a refresh when the access token is gone (page reload)', async () => {
    tokenStore.set('x', 'stored-refresh');
    tokenStore.clear(); // simulate memory loss but keep the refresh token
    window.localStorage.setItem('railseat.refresh', 'stored-refresh');
    server.use(
      http.get(apiUrl('/auth/me/'), ({ request }) =>
        request.headers.get('authorization') === 'Bearer fresh'
          ? HttpResponse.json(makeUser({ email: 'back@example.com' }))
          : HttpResponse.json(
              { error: { code: 'NOT_AUTHENTICATED', message: 'no' } },
              { status: 401 },
            ),
      ),
      http.post(apiUrl('/auth/refresh/'), () =>
        HttpResponse.json({ access: 'fresh', refresh: 'rotated' }),
      ),
    );
    renderApp(<Probe />);
    await waitFor(() => expect(screen.getByTestId('email')).toHaveTextContent('back@example.com'));
    expect(tokenStore.getRefresh()).toBe('rotated');
  });

  it('becomes anonymous when the stored session is no longer valid', async () => {
    window.localStorage.setItem('railseat.refresh', 'dead');
    server.use(
      http.get(apiUrl('/auth/me/'), () =>
        HttpResponse.json({ error: { code: 'NOT_AUTHENTICATED', message: 'no' } }, { status: 401 }),
      ),
      http.post(apiUrl('/auth/refresh/'), () =>
        HttpResponse.json({ error: { code: 'TOKEN_NOT_VALID', message: 'no' } }, { status: 401 }),
      ),
    );
    renderApp(<Probe />);
    await waitFor(() => expect(screen.getByTestId('status')).toHaveTextContent('anonymous'));
    expect(tokenStore.getRefresh()).toBeNull();
  });

  it('logs in (email trimmed and lower-cased), stores the tokens, then logs out', async () => {
    let body: unknown = null;
    let loggedOut = false;
    server.use(
      http.post(apiUrl('/auth/login/'), async ({ request }) => {
        body = await request.json();
        return HttpResponse.json({
          access: 'a1',
          refresh: 'r1',
          user: makeUser({ email: 'p1@rail.test' }),
        });
      }),
      http.post(apiUrl('/auth/logout/'), () => {
        loggedOut = true;
        return new HttpResponse(null, { status: 205 });
      }),
    );
    renderApp(<Probe />);
    await userEvent.click(screen.getByText('login'));
    await waitFor(() => expect(screen.getByTestId('status')).toHaveTextContent('authenticated'));
    expect(body).toEqual({ email: 'p1@rail.test', password: 'Pass@123' });
    expect(tokenStore.getAccess()).toBe('a1');
    expect(tokenStore.getRefresh()).toBe('r1');

    await userEvent.click(screen.getByText('logout'));
    await waitFor(() => expect(screen.getByTestId('status')).toHaveTextContent('anonymous'));
    expect(loggedOut).toBe(true);
    expect(tokenStore.getAccess()).toBeNull();
    expect(tokenStore.getRefresh()).toBeNull();
  });

  it('logs out locally even if the server call fails', async () => {
    signIn();
    server.use(http.post(apiUrl('/auth/logout/'), () => HttpResponse.error()));
    renderApp(<Probe />);
    await waitFor(() => expect(screen.getByTestId('status')).toHaveTextContent('authenticated'));
    await userEvent.click(screen.getByText('logout'));
    await waitFor(() => expect(screen.getByTestId('status')).toHaveTextContent('anonymous'));
  });

  it('goes to /login?next= when the API reports the session is gone', async () => {
    signIn();
    renderApp(
      <Routes>
        <Route path="*" element={<Probe />} />
      </Routes>,
      { route: '/bookings?tab=past' },
    );
    await waitFor(() => expect(screen.getByTestId('status')).toHaveTextContent('authenticated'));
    // what the API client does after a failed token refresh
    const { act } = await import('@testing-library/react');
    // the handler is registered by AuthProvider; trigger it through the client the same way a failed refresh does
    server.use(
      http.get(apiUrl('/anything/'), () =>
        HttpResponse.json({ error: { code: 'NOT_AUTHENTICATED', message: 'x' } }, { status: 401 }),
      ),
      http.post(apiUrl('/auth/refresh/'), () =>
        HttpResponse.json({ error: { code: 'TOKEN_NOT_VALID', message: 'x' } }, { status: 401 }),
      ),
    );
    const { api } = await import('@/api/client');
    await act(async () => {
      await api.get('/anything/').catch(() => undefined);
    });
    await waitFor(() =>
      expect(screen.getByTestId('location')).toHaveTextContent(
        '/login?next=%2Fbookings%3Ftab%3Dpast',
      ),
    );
    expect(screen.getByTestId('status')).toHaveTextContent('anonymous');
    setAuthFailureHandler(null);
  });
});

function Protected() {
  return (
    <Routes>
      <Route path="/login" element={<p>login page</p>} />
      <Route element={<RequireAuth />}>
        <Route path="/secret" element={<p>secret content</p>} />
      </Route>
      <Route element={<RequireRole roles={['ADMIN', 'OPS']} />}>
        <Route path="/admin" element={<p>admin content</p>} />
      </Route>
    </Routes>
  );
}

describe('route guards', () => {
  it('RequireAuth redirects anonymous users to /login with the original path', async () => {
    renderApp(<Protected />, { route: '/secret?x=1' });
    expect(await screen.findByText('login page')).toBeInTheDocument();
    expect(screen.getByTestId('location')).toHaveTextContent('/login?next=%2Fsecret%3Fx%3D1');
  });

  it('RequireAuth shows a loading skeleton while the session is restored, then the page', async () => {
    signIn();
    renderApp(<Protected />, { route: '/secret' });
    expect(screen.getByRole('status', { name: 'Loading' })).toBeInTheDocument();
    expect(await screen.findByText('secret content')).toBeInTheDocument();
  });

  it('RequireRole lets staff in and shows a 403 page to passengers', async () => {
    signIn(makeUser({ role: 'PASSENGER' }));
    const { unmount } = renderApp(<Protected />, { route: '/admin' });
    expect(await screen.findByText('403 - Not allowed')).toBeInTheDocument();
    expect(screen.queryByText('admin content')).toBeNull();
    unmount();

    signIn(makeUser({ role: 'OPS' }));
    renderApp(<Protected />, { route: '/admin' });
    expect(await screen.findByText('admin content')).toBeInTheDocument();
  });

  it('RequireRole sends anonymous users to login', async () => {
    renderApp(<Protected />, { route: '/admin' });
    expect(await screen.findByText('login page')).toBeInTheDocument();
  });
});
