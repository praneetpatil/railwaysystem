import { useSyncExternalStore } from 'react';
import { safeGet, safeSet } from './storage';

export type Theme = 'light' | 'dark';
export const THEME_KEY = 'railseat.theme';

const listeners = new Set<() => void>();

function current(): Theme {
  return document.documentElement.classList.contains('dark') ? 'dark' : 'light';
}

/** Initial theme: the saved choice, else the operating system preference. */
export function initialTheme(): Theme {
  const saved = safeGet(THEME_KEY);
  if (saved === 'dark' || saved === 'light') return saved;
  return typeof window.matchMedia === 'function' &&
    window.matchMedia('(prefers-color-scheme: dark)').matches
    ? 'dark'
    : 'light';
}

export function applyTheme(theme: Theme, persist = true): void {
  document.documentElement.classList.toggle('dark', theme === 'dark');
  if (persist) safeSet(THEME_KEY, theme);
  listeners.forEach((l) => l());
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

/** Current theme (re-renders on change) and a setter that also saves the choice. */
export function useTheme(): { theme: Theme; setTheme: (t: Theme) => void; toggle: () => void } {
  const theme = useSyncExternalStore(subscribe, current, () => 'light' as Theme);
  return {
    theme,
    setTheme: (t) => applyTheme(t),
    toggle: () => applyTheme(current() === 'dark' ? 'light' : 'dark'),
  };
}
