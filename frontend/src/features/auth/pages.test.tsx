import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { tokenStore } from '@/api/tokens';
import { AppRoutes } from '@/routes/AppRoutes';
import { server } from '@/test/server';
import { apiUrl, makeUser, renderApp, signIn } from '@/test/utils';

const error = (
  code: string,
  message: string,
  status: number,
  details: Record<string, unknown> = {},
) => HttpResponse.json({ error: { code, message, details } }, { status });

describe('LoginPage', () => {
  it('validates on blur with inline messages', async () => {
    renderApp(<AppRoutes />, { route: '/login' });
    const email = await screen.findByLabelText(/Email/);
    await userEvent.type(email, 'not-an-email');
    await userEvent.tab();
    expect(await screen.findByText('Enter a valid email address')).toBeInTheDocument();
    expect(email).toHaveAttribute('aria-invalid', 'true');
    await userEvent.click(screen.getByLabelText(/Password/));
    await userEvent.tab();
    expect(await screen.findByText('Enter your password')).toBeInTheDocument();
  });

  it('logs in, shows a toast and goes to ?next=', async () => {
    server.use(
      http.post(apiUrl('/auth/login/'), () =>
        HttpResponse.json({ access: 'a', refresh: 'r', user: makeUser() }),
      ),
    );
    renderApp(<AppRoutes />, { route: '/login?next=%2Faccount' });
    await userEvent.type(await screen.findByLabelText(/Email/), 'p1@rail.test');
    await userEvent.type(screen.getByLabelText(/Password/), 'Pass@123');
    await userEvent.click(screen.getByRole('button', { name: 'Log in' }));
    expect(await screen.findByText('Welcome back!')).toBeInTheDocument();
    await waitFor(() => expect(screen.getByTestId('location')).toHaveTextContent('/account'));
    expect(tokenStore.getRefresh()).toBe('r');
  });

  it('shows "Incorrect email or password." for a 401 and stays on the page', async () => {
    server.use(
      http.post(apiUrl('/auth/login/'), () => error('NO_ACTIVE_ACCOUNT', 'No active account', 401)),
    );
    renderApp(<AppRoutes />, { route: '/login' });
    await userEvent.type(await screen.findByLabelText(/Email/), 'p1@rail.test');
    await userEvent.type(screen.getByLabelText(/Password/), 'wrong');
    await userEvent.click(screen.getByRole('button', { name: 'Log in' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Incorrect email or password.');
    expect(screen.getByTestId('location')).toHaveTextContent('/login');
    expect(screen.getByRole('button', { name: 'Log in' })).toBeEnabled(); // not stuck in a loading state
  });

  it('explains throttling (429)', async () => {
    server.use(
      http.post(apiUrl('/auth/login/'), () => error('THROTTLED', 'Request was throttled.', 429)),
    );
    renderApp(<AppRoutes />, { route: '/login' });
    await userEvent.type(await screen.findByLabelText(/Email/), 'p1@rail.test');
    await userEvent.type(screen.getByLabelText(/Password/), 'x');
    await userEvent.click(screen.getByRole('button', { name: 'Log in' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Too many attempts');
  });

  it('ignores a ?next= that would leave the site', async () => {
    server.use(
      http.post(apiUrl('/auth/login/'), () =>
        HttpResponse.json({ access: 'a', refresh: 'r', user: makeUser() }),
      ),
    );
    renderApp(<AppRoutes />, { route: '/login?next=https%3A%2F%2Fevil.example' });
    await userEvent.type(await screen.findByLabelText(/Email/), 'p1@rail.test');
    await userEvent.type(screen.getByLabelText(/Password/), 'Pass@123');
    await userEvent.click(screen.getByRole('button', { name: 'Log in' }));
    await waitFor(() => expect(screen.getByTestId('location')).toHaveTextContent(/^\/$/));
  });

  it('redirects already signed-in users away from the login page', async () => {
    signIn();
    renderApp(<AppRoutes />, { route: '/login?next=%2Faccount' });
    await waitFor(() => expect(screen.getByTestId('location')).toHaveTextContent('/account'));
  });
});

describe('RegisterPage', () => {
  async function fillValid() {
    await userEvent.type(await screen.findByLabelText(/Full name/), 'Asha Rao');
    await userEvent.type(screen.getByLabelText(/^Email/), ' Asha@Example.com ');
    await userEvent.type(screen.getByLabelText(/Mobile number/), '9876543210');
    await userEvent.type(screen.getByLabelText(/^Password/), 'Kv7rail-Ticket');
    await userEvent.selectOptions(screen.getByLabelText(/Gender/), 'F');
  }

  it('validates mobile and password rules inline', async () => {
    renderApp(<AppRoutes />, { route: '/register' });
    await userEvent.type(await screen.findByLabelText(/Mobile number/), '1234567890');
    await userEvent.tab();
    expect(
      await screen.findByText('Enter a 10-digit mobile number starting with 6-9'),
    ).toBeInTheDocument();
    await userEvent.type(screen.getByLabelText(/^Password/), 'onlyletters');
    await userEvent.tab();
    expect(await screen.findByText('Include at least one digit')).toBeInTheDocument();
  });

  it('checks the ID number against the chosen ID type', async () => {
    renderApp(<AppRoutes />, { route: '/register' });
    await fillValid();
    await userEvent.selectOptions(screen.getByLabelText('ID type'), 'PAN');
    await userEvent.type(screen.getByLabelText('ID number'), '123');
    await userEvent.click(screen.getByRole('button', { name: 'Create account' }));
    expect(await screen.findByText('PAN looks like ABCDE1234F')).toBeInTheDocument();
  });

  it('sends a clean body and signs the user in', async () => {
    let body: Record<string, unknown> = {};
    server.use(
      http.post(apiUrl('/auth/register/'), async ({ request }) => {
        body = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(
          { access: 'a', refresh: 'r', user: makeUser({ email: 'asha@example.com' }) },
          { status: 201 },
        );
      }),
    );
    renderApp(<AppRoutes />, { route: '/register' });
    await fillValid();
    await userEvent.selectOptions(screen.getByLabelText('ID type'), 'PAN');
    await userEvent.type(screen.getByLabelText('ID number'), 'abcde 1234f');
    await userEvent.click(screen.getByRole('button', { name: 'Create account' }));
    expect(await screen.findByText('Account created. Welcome to RailSeat!')).toBeInTheDocument();
    expect(body).toEqual({
      email: 'asha@example.com',
      password: 'Kv7rail-Ticket',
      full_name: 'Asha Rao',
      mobile: '9876543210',
      gender: 'F',
      id_proof_type: 'PAN',
      id_proof_no: 'ABCDE1234F',
    });
    await waitFor(() => expect(screen.getByTestId('location')).toHaveTextContent(/^\/$/));
  });

  it('maps server validation errors onto the fields', async () => {
    server.use(
      http.post(apiUrl('/auth/register/'), () =>
        error('VALIDATION_ERROR', 'Invalid input.', 400, {
          fields: {
            email: ['A user with this email already exists.'],
            password: ['This password is too common.'],
          },
        }),
      ),
    );
    renderApp(<AppRoutes />, { route: '/register' });
    await fillValid();
    await userEvent.click(screen.getByRole('button', { name: 'Create account' }));
    expect(await screen.findByText('A user with this email already exists.')).toBeInTheDocument();
    expect(screen.getByText('This password is too common.')).toBeInTheDocument();
    expect(screen.getByLabelText(/^Email/)).toHaveAttribute('aria-invalid', 'true');
    expect(screen.getByTestId('location')).toHaveTextContent('/register');
  });
});

describe('AccountPage', () => {
  const me = makeUser({
    full_name: 'Asha Rao',
    mobile: '9876543210',
    gender: 'F',
    id_proof_type: 'AADHAAR',
    id_proof_no: 'XXXXXXXX1234',
  });

  it('shows the profile with the masked ID and the read-only email and role', async () => {
    signIn(me);
    renderApp(<AppRoutes />, { route: '/account' });
    expect(await screen.findByRole('heading', { name: 'Your account' })).toBeInTheDocument();
    expect(screen.getByText('XXXXXXXX1234')).toBeInTheDocument();
    expect(screen.getByText('p1@rail.test')).toBeInTheDocument();
    expect(screen.getByText('PASSENGER')).toBeInTheDocument();
    expect(screen.getByLabelText(/Full name/)).toHaveValue('Asha Rao');
    expect(screen.getByRole('button', { name: 'Save changes' })).toBeDisabled(); // nothing changed yet
  });

  it('saves only what changed and updates the page', async () => {
    signIn(me);
    let body: Record<string, unknown> = {};
    server.use(
      http.patch(apiUrl('/auth/me/'), async ({ request }) => {
        body = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json({ ...me, full_name: 'Asha R. Rao' });
      }),
    );
    renderApp(<AppRoutes />, { route: '/account' });
    const name = await screen.findByLabelText(/Full name/);
    await userEvent.clear(name);
    await userEvent.type(name, 'Asha R. Rao');
    await userEvent.click(screen.getByRole('button', { name: 'Save changes' }));
    expect(await screen.findByText('Profile updated.')).toBeInTheDocument();
    expect(body).toEqual({ full_name: 'Asha R. Rao', mobile: '9876543210', gender: 'F' }); // no ID: it was left blank
    await waitFor(() => expect(screen.getByLabelText(/Full name/)).toHaveValue('Asha R. Rao'));
  });

  it('validates a new ID number and shows server errors', async () => {
    signIn(me);
    server.use(
      http.patch(apiUrl('/auth/me/'), () =>
        error('VALIDATION_ERROR', 'Invalid input.', 400, {
          fields: { mobile: ['Mobile must be 10 digits starting with 6-9.'] },
        }),
      ),
    );
    renderApp(<AppRoutes />, { route: '/account' });
    await userEvent.type(await screen.findByLabelText('New ID number'), '12');
    await userEvent.click(screen.getByLabelText(/Full name/));
    await userEvent.tab();
    await userEvent.click(screen.getByRole('button', { name: 'Save changes' }));
    expect(await screen.findByText('Aadhaar is 12 digits')).toBeInTheDocument();

    await userEvent.clear(screen.getByLabelText('New ID number'));
    await userEvent.type(screen.getByLabelText('New ID number'), '123412341234');
    await userEvent.click(screen.getByRole('button', { name: 'Save changes' }));
    expect(
      await screen.findByText('Mobile must be 10 digits starting with 6-9.'),
    ).toBeInTheDocument();
  });

  it('checks the new-password rules and the confirmation before calling the API', async () => {
    signIn(me);
    renderApp(<AppRoutes />, { route: '/account' });
    await userEvent.type(await screen.findByLabelText(/^Current password/), 'old');
    await userEvent.type(screen.getByLabelText(/^New password/), 'Newpass123');
    await userEvent.type(screen.getByLabelText(/^Repeat new password/), 'Different1');
    await userEvent.click(screen.getByRole('button', { name: 'Change password' }));
    expect(await screen.findByText('Passwords do not match')).toBeInTheDocument();
  });

  it('changes the password, then signs out and goes to /login', async () => {
    signIn(me);
    let body: unknown = null;
    server.use(
      http.post(apiUrl('/auth/change-password/'), async ({ request }) => {
        body = await request.json();
        return new HttpResponse(null, { status: 204 });
      }),
      http.post(apiUrl('/auth/logout/'), () => new HttpResponse(null, { status: 205 })),
    );
    renderApp(<AppRoutes />, { route: '/account' });
    await userEvent.type(await screen.findByLabelText(/^Current password/), 'Pass@123');
    await userEvent.type(screen.getByLabelText(/^New password/), 'Newpass123');
    await userEvent.type(screen.getByLabelText(/^Repeat new password/), 'Newpass123');
    await userEvent.click(screen.getByRole('button', { name: 'Change password' }));
    expect(await screen.findByText('Password changed. Please log in again.')).toBeInTheDocument();
    expect(body).toEqual({ old_password: 'Pass@123', new_password: 'Newpass123' });
    await waitFor(() => expect(screen.getByTestId('location')).toHaveTextContent('/login'));
    expect(tokenStore.getRefresh()).toBeNull();
  });

  it('shows a wrong current password on that field', async () => {
    signIn(me);
    server.use(
      http.post(apiUrl('/auth/change-password/'), () =>
        error('WRONG_PASSWORD', 'Old password is incorrect.', 422),
      ),
    );
    renderApp(<AppRoutes />, { route: '/account' });
    await userEvent.type(await screen.findByLabelText(/^Current password/), 'nope');
    await userEvent.type(screen.getByLabelText(/^New password/), 'Newpass123');
    await userEvent.type(screen.getByLabelText(/^Repeat new password/), 'Newpass123');
    await userEvent.click(screen.getByRole('button', { name: 'Change password' }));
    expect(await screen.findByText('Current password is incorrect')).toBeInTheDocument();
    expect(screen.getByTestId('location')).toHaveTextContent('/account');
  });
});
