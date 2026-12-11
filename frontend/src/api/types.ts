import type { components } from './schema';

type Schemas = components['schemas'];

export type User = Schemas['User'];
export type TokenPair = Schemas['TokenPair'];
export type RegisterInput = Schemas['Register'];
export type ProfileUpdate = Schemas['PatchedProfileUpdate'];
export type ChangePasswordInput = Schemas['ChangePassword'];

export type Role = 'PASSENGER' | 'CLERK' | 'ADMIN' | 'OPS';
