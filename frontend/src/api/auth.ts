import { api } from './client';
import { tokenStore } from './tokens';
import type { ChangePasswordInput, ProfileUpdate, RegisterInput, TokenPair, User } from './types';

export const authApi = {
  async login(email: string, password: string): Promise<TokenPair> {
    const { data } = await api.post<TokenPair>('/auth/login/', { email, password });
    return data;
  },
  async register(input: RegisterInput): Promise<TokenPair> {
    const { data } = await api.post<TokenPair>('/auth/register/', input);
    return data;
  },
  async me(): Promise<User> {
    const { data } = await api.get<User>('/auth/me/');
    return data;
  },
  async updateMe(input: ProfileUpdate): Promise<User> {
    const { data } = await api.patch<User>('/auth/me/', input);
    return data;
  },
  async changePassword(input: ChangePasswordInput): Promise<void> {
    await api.post('/auth/change-password/', input);
  },
  /** Best effort: blacklist the refresh token; local logout never depends on it. */
  async logout(): Promise<void> {
    const refresh = tokenStore.getRefresh();
    if (!refresh) return;
    try {
      await api.post('/auth/logout/', { refresh });
    } catch {
      /* the token expires anyway */
    }
  },
};
