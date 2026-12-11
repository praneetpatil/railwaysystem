import { cn } from './cn';
import { safeGet, safeGetJson, safeRemove, safeSet } from './storage';
import { applyTheme, initialTheme, THEME_KEY } from './theme';

describe('cn', () => {
  it('joins truthy class names and skips the rest', () => {
    expect(cn('a', false, null, undefined, 'b')).toBe('a b');
    expect(cn()).toBe('');
  });
});

describe('storage helpers', () => {
  it('reads, writes and removes', () => {
    safeSet('k', 'v');
    expect(safeGet('k')).toBe('v');
    safeRemove('k');
    expect(safeGet('k')).toBeNull();
  });

  it('never throws when localStorage is unavailable', () => {
    vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => {
      throw new Error('blocked');
    });
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new Error('blocked');
    });
    vi.spyOn(Storage.prototype, 'removeItem').mockImplementation(() => {
      throw new Error('blocked');
    });
    expect(safeGet('k')).toBeNull();
    expect(() => safeSet('k', 'v')).not.toThrow();
    expect(() => safeRemove('k')).not.toThrow();
    expect(safeGetJson('k', { a: 1 })).toEqual({ a: 1 });
  });

  it('falls back on invalid JSON', () => {
    safeSet('json', '{not json');
    expect(safeGetJson('json', 42)).toBe(42);
    safeSet('json', '{"a":2}');
    expect(safeGetJson('json', {})).toEqual({ a: 2 });
  });
});

describe('theme', () => {
  it('uses the saved choice before the system preference', () => {
    safeSet(THEME_KEY, 'dark');
    expect(initialTheme()).toBe('dark');
    safeSet(THEME_KEY, 'light');
    expect(initialTheme()).toBe('light');
  });

  it('falls back to the system preference', () => {
    vi.spyOn(window, 'matchMedia').mockReturnValue({ matches: true } as MediaQueryList);
    expect(initialTheme()).toBe('dark');
  });

  it('applies the dark class and remembers the choice', () => {
    applyTheme('dark');
    expect(document.documentElement).toHaveClass('dark');
    expect(safeGet(THEME_KEY)).toBe('dark');
    applyTheme('light');
    expect(document.documentElement).not.toHaveClass('dark');
  });
});
