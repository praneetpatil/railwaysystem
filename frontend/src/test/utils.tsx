import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, type RenderResult } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import type { ReactElement } from 'react';
import { MemoryRouter, useLocation } from 'react-router-dom';
import type { User } from '@/api/types';
import { tokenStore } from '@/api/tokens';
import { Toaster } from '@/components/ui/Toast';
import { AuthProvider } from '@/features/auth/AuthProvider';
import { server } from './server';

export function makeUser(overrides: Partial<User> = {}): User {
  return {
    id: 1,
    email: 'p1@rail.test',
    username: 'p1',
    full_name: 'Asha Rao',
    mobile: '9876543210',
    gender: 'F',
    date_of_birth: null,
    id_proof_type: null,
    id_proof_no: null,
    role: 'PASSENGER',
    created_at: '2026-01-01T00:00:00Z',
    ...overrides,
  } as User;
}

export function apiUrl(path: string): string {
  return `*/api/v1${path}`;
}

/** Make the next page load behave as "already signed in as ``user``" (stored refresh token + /auth/me/). */
export function signIn(user: User = makeUser()): void {
  tokenStore.set('access-token', 'refresh-token');
  server.use(http.get(apiUrl('/auth/me/'), () => HttpResponse.json(user)));
}

/** Shows the current path so tests can assert redirects. */
export function LocationProbe() {
  const loc = useLocation();
  return <div data-testid="location">{loc.pathname + loc.search}</div>;
}

export function renderApp(
  ui: ReactElement,
  { route = '/' }: { route?: string } = {},
): RenderResult {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[route]}>
        <AuthProvider>
          {ui}
          <LocationProbe />
          <Toaster />
        </AuthProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

/** Router only (no auth) for presentational components that contain links. */
export function renderWithRouter(
  ui: ReactElement,
  { route = '/' }: { route?: string } = {},
): RenderResult {
  return render(<MemoryRouter initialEntries={[route]}>{ui}</MemoryRouter>);
}
