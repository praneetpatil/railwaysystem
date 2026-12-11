import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import { authApi } from '@/api/auth';
import { setAuthFailureHandler } from '@/api/client';
import { tokenStore } from '@/api/tokens';
import type { RegisterInput, Role, User } from '@/api/types';
import { AuthContext, type AuthContextValue, type AuthStatus } from './AuthContext';

/** Keeps the session: restores it from the stored refresh token, logs in / out, handles expiry. */
export function AuthProvider({ children }: { children: ReactNode }) {
  const [status, setStatus] = useState<AuthStatus>('loading');
  const [user, setUserState] = useState<User | null>(null);
  const navigate = useNavigate();
  const location = useLocation();
  const here = useRef(location);
  here.current = location;

  const clear = useCallback(() => {
    tokenStore.clear();
    setUserState(null);
    setStatus('anonymous');
  }, []);

  // restore the session on first load
  useEffect(() => {
    let cancelled = false;
    if (!tokenStore.getRefresh()) {
      setStatus('anonymous');
      return;
    }
    authApi
      .me() // a 401 here triggers the one shared token refresh in the API client
      .then((u) => {
        if (cancelled) return;
        setUserState(u);
        setStatus('authenticated');
      })
      .catch(() => {
        if (!cancelled) clear();
      });
    return () => {
      cancelled = true;
    };
  }, [clear]);

  // the API client calls this when a token refresh fails: log out and go to /login?next=
  useEffect(() => {
    setAuthFailureHandler(() => {
      clear();
      const { pathname, search } = here.current;
      if (!pathname.startsWith('/login')) {
        navigate(`/login?next=${encodeURIComponent(pathname + search)}`, { replace: true });
      }
    });
    return () => setAuthFailureHandler(null);
  }, [clear, navigate]);

  const login = useCallback(async (email: string, password: string) => {
    const data = await authApi.login(email.trim().toLowerCase(), password);
    tokenStore.set(data.access, data.refresh);
    setUserState(data.user);
    setStatus('authenticated');
    return data.user;
  }, []);

  const register = useCallback(async (input: RegisterInput) => {
    const data = await authApi.register(input);
    tokenStore.set(data.access, data.refresh);
    setUserState(data.user);
    setStatus('authenticated');
    return data.user;
  }, []);

  const logout = useCallback(async () => {
    await authApi.logout();
    clear();
  }, [clear]);

  const hasRole = useCallback(
    (...roles: Role[]) => user !== null && roles.includes(user.role as Role),
    [user],
  );

  const value = useMemo<AuthContextValue>(
    () => ({ status, user, login, register, logout, setUser: setUserState, hasRole }),
    [status, user, login, register, logout, hasRole],
  );
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}
