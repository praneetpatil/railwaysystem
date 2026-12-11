import axios, { type AxiosError, type InternalAxiosRequestConfig } from 'axios';
import { toApiError } from './errors';
import { tokenStore } from './tokens';

const baseURL = import.meta.env.VITE_API_BASE_URL ?? '/api/v1';

/** The app-wide axios instance: bearer token, one shared refresh on 401, ApiError mapping. */
export const api = axios.create({ baseURL, headers: { 'Content-Type': 'application/json' } });

/** A client without interceptors, used only for the refresh call itself. */
const bare = axios.create({ baseURL, headers: { 'Content-Type': 'application/json' } });

type RetryConfig = InternalAxiosRequestConfig & { _retried?: boolean };

let onAuthFailure: (() => void) | null = null;

/** Called once when the session cannot be refreshed (the app logs out and goes to /login). */
export function setAuthFailureHandler(handler: (() => void) | null): void {
  onAuthFailure = handler;
}

const AUTH_PATHS = ['/auth/login/', '/auth/register/', '/auth/refresh/'];
const isAuthPath = (url?: string): boolean => AUTH_PATHS.some((p) => url?.includes(p));

let refreshing: Promise<string> | null = null;

/** Exchange the stored refresh token for new tokens. Concurrent callers share ONE request. */
export function refreshAccessToken(): Promise<string> {
  refreshing ??= (async () => {
    const refresh = tokenStore.getRefresh();
    if (!refresh) throw new Error('no refresh token');
    const { data } = await bare.post<{ access: string; refresh?: string }>('/auth/refresh/', {
      refresh,
    });
    tokenStore.set(data.access, data.refresh ?? refresh);
    return data.access;
  })().finally(() => {
    refreshing = null;
  });
  return refreshing;
}

api.interceptors.request.use((config) => {
  const token = tokenStore.getAccess();
  if (token && !config.headers.has('Authorization')) {
    config.headers.set('Authorization', `Bearer ${token}`);
  }
  return config;
});

api.interceptors.response.use(
  (response) => response,
  async (error: AxiosError) => {
    const original = error.config as RetryConfig | undefined;
    if (
      error.response?.status === 401 &&
      original &&
      !original._retried &&
      !isAuthPath(original.url)
    ) {
      original._retried = true;
      let token: string;
      try {
        token = await refreshAccessToken(); // queued behind the one running refresh
      } catch {
        tokenStore.clear();
        onAuthFailure?.();
        throw toApiError(error);
      }
      original.headers.set('Authorization', `Bearer ${token}`);
      return api.request(original); // a failure of the retried call propagates as an ApiError
    }
    throw toApiError(error);
  },
);
