import { http, HttpResponse } from 'msw';
import { server } from '@/test/server';
import { apiUrl } from '@/test/utils';
import { api, setAuthFailureHandler } from './client';
import { ApiError } from './errors';
import { tokenStore } from './tokens';

describe('api client', () => {
  it('sends the bearer token', async () => {
    tokenStore.set('abc', 'r1');
    let header: string | null = null;
    server.use(
      http.get(apiUrl('/ping/'), ({ request }) => {
        header = request.headers.get('authorization');
        return HttpResponse.json({ ok: true });
      }),
    );
    await api.get('/ping/');
    expect(header).toBe('Bearer abc');
  });

  it('refreshes ONCE for concurrent 401s, queues the other requests and retries them', async () => {
    tokenStore.set('old', 'refresh-1');
    let refreshCalls = 0;
    const seen: string[] = [];
    server.use(
      http.get(apiUrl('/things/:id/'), ({ request, params }) => {
        const auth = request.headers.get('authorization');
        seen.push(`${params['id']}:${auth}`);
        if (auth !== 'Bearer new')
          return HttpResponse.json(
            { error: { code: 'NOT_AUTHENTICATED', message: 'expired' } },
            { status: 401 },
          );
        return HttpResponse.json({ id: params['id'] });
      }),
      http.post(apiUrl('/auth/refresh/'), async () => {
        refreshCalls += 1;
        await new Promise((r) => setTimeout(r, 30)); // slow enough for all three to be waiting
        return HttpResponse.json({ access: 'new', refresh: 'refresh-2' });
      }),
    );
    const results = await Promise.all([
      api.get('/things/1/'),
      api.get('/things/2/'),
      api.get('/things/3/'),
    ]);
    expect(results.map((r) => r.data.id)).toEqual(['1', '2', '3']);
    expect(refreshCalls).toBe(1);
    expect(tokenStore.getAccess()).toBe('new');
    expect(tokenStore.getRefresh()).toBe('refresh-2'); // rotated token stored
    expect(seen.filter((s) => s.endsWith('Bearer new'))).toHaveLength(3);
  });

  it('logs out through the handler when the refresh fails', async () => {
    tokenStore.set('old', 'refresh-1');
    const handler = vi.fn();
    setAuthFailureHandler(handler);
    server.use(
      http.get(apiUrl('/secure/'), () =>
        HttpResponse.json(
          { error: { code: 'NOT_AUTHENTICATED', message: 'nope' } },
          { status: 401 },
        ),
      ),
      http.post(apiUrl('/auth/refresh/'), () =>
        HttpResponse.json({ error: { code: 'TOKEN_NOT_VALID', message: 'bad' } }, { status: 401 }),
      ),
    );
    await expect(api.get('/secure/')).rejects.toMatchObject({ status: 401 });
    expect(handler).toHaveBeenCalledTimes(1);
    expect(tokenStore.getAccess()).toBeNull();
    expect(tokenStore.getRefresh()).toBeNull();
  });

  it('logs out when there is no refresh token at all', async () => {
    const handler = vi.fn();
    setAuthFailureHandler(handler);
    server.use(
      http.get(apiUrl('/secure/'), () =>
        HttpResponse.json(
          { error: { code: 'NOT_AUTHENTICATED', message: 'nope' } },
          { status: 401 },
        ),
      ),
    );
    await expect(api.get('/secure/')).rejects.toBeInstanceOf(ApiError);
    expect(handler).toHaveBeenCalledTimes(1);
  });

  it('does not try to refresh failed logins', async () => {
    tokenStore.set('x', 'r');
    let refreshes = 0;
    server.use(
      http.post(apiUrl('/auth/login/'), () =>
        HttpResponse.json(
          { error: { code: 'NO_ACTIVE_ACCOUNT', message: 'wrong' } },
          { status: 401 },
        ),
      ),
      http.post(apiUrl('/auth/refresh/'), () => {
        refreshes += 1;
        return HttpResponse.json({ access: 'y' });
      }),
    );
    await expect(api.post('/auth/login/', {})).rejects.toMatchObject({ code: 'NO_ACTIVE_ACCOUNT' });
    expect(refreshes).toBe(0);
  });

  it('keeps the session when the retried request fails for another reason', async () => {
    tokenStore.set('old', 'refresh-1');
    const handler = vi.fn();
    setAuthFailureHandler(handler);
    server.use(
      http.get(apiUrl('/forbidden/'), ({ request }) =>
        request.headers.get('authorization') === 'Bearer new'
          ? HttpResponse.json(
              { error: { code: 'PERMISSION_DENIED', message: 'no' } },
              { status: 403 },
            )
          : HttpResponse.json(
              { error: { code: 'NOT_AUTHENTICATED', message: 'expired' } },
              { status: 401 },
            ),
      ),
      http.post(apiUrl('/auth/refresh/'), () => HttpResponse.json({ access: 'new' })),
    );
    await expect(api.get('/forbidden/')).rejects.toMatchObject({
      status: 403,
      code: 'PERMISSION_DENIED',
    });
    expect(handler).not.toHaveBeenCalled();
    expect(tokenStore.getAccess()).toBe('new');
  });
});

describe('error mapping', () => {
  it('maps the backend error shape to ApiError', async () => {
    server.use(
      http.post(apiUrl('/x/'), () =>
        HttpResponse.json(
          {
            error: {
              code: 'VALIDATION_ERROR',
              message: 'Invalid input.',
              details: { fields: { email: ['Taken'], password: 'Too short' } },
            },
          },
          { status: 400 },
        ),
      ),
    );
    const err = (await api.post('/x/', {}).catch((e: unknown) => e)) as ApiError;
    expect(err).toBeInstanceOf(ApiError);
    expect([err.status, err.code, err.message]).toEqual([
      400,
      'VALIDATION_ERROR',
      'Invalid input.',
    ]);
    expect(err.fieldErrors).toEqual({ email: ['Taken'], password: ['Too short'] });
  });

  it('handles non-JSON errors and network failures', async () => {
    server.use(http.get(apiUrl('/boom/'), () => new HttpResponse('Server Error', { status: 500 })));
    await expect(api.get('/boom/')).rejects.toMatchObject({ status: 500, code: 'HTTP_ERROR' });
    server.use(http.get(apiUrl('/down/'), () => HttpResponse.error()));
    await expect(api.get('/down/')).rejects.toMatchObject({ status: 0, code: 'NETWORK_ERROR' });
  });
});
