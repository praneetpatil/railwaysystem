import { LogOut, Shield, UserRound } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { Button } from '@/components/ui/Button';
import { useAuth } from '@/features/auth/useAuth';

function initials(name: string): string {
  return (
    name
      .split(/\s+/)
      .filter(Boolean)
      .slice(0, 2)
      .map((p) => p[0]!.toUpperCase())
      .join('') || '?'
  );
}

/** Avatar button with a small menu (Account, Admin console, Log out); "Log in" when signed out. */
export function UserMenu() {
  const { status, user, logout, hasRole } = useAuth();
  const navigate = useNavigate();
  const [open, setOpen] = useState(false);
  const root = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => {
      if (!root.current?.contains(e.target as Node)) setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && setOpen(false);
    document.addEventListener('mousedown', onDown);
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('mousedown', onDown);
      document.removeEventListener('keydown', onKey);
    };
  }, [open]);

  if (status !== 'authenticated' || !user) {
    return (
      <Button size="sm" onClick={() => navigate('/login')}>
        Log in
      </Button>
    );
  }
  return (
    <div ref={root} className="relative">
      <button
        type="button"
        aria-haspopup="menu"
        aria-expanded={open}
        aria-label={`Account menu for ${user.full_name}`}
        onClick={() => setOpen((o) => !o)}
        className="flex h-10 w-10 items-center justify-center rounded-full bg-primary text-small font-semibold text-primary-fg"
      >
        {initials(user.full_name)}
      </button>
      {open && (
        <div
          role="menu"
          aria-label="Account"
          className="absolute right-0 top-12 z-30 w-56 rounded-md border border-border bg-surface p-1 shadow-popover"
        >
          <p className="truncate px-3 py-2 text-small text-text-muted">{user.email}</p>
          <Link
            role="menuitem"
            to="/account"
            onClick={() => setOpen(false)}
            className="flex min-h-10 items-center gap-2 rounded-sm px-3 text-small hover:bg-primary-soft"
          >
            <UserRound aria-hidden className="h-4 w-4" /> Account
          </Link>
          {hasRole('ADMIN', 'OPS') && (
            <Link
              role="menuitem"
              to="/admin"
              onClick={() => setOpen(false)}
              className="flex min-h-10 items-center gap-2 rounded-sm px-3 text-small hover:bg-primary-soft"
            >
              <Shield aria-hidden className="h-4 w-4" /> Admin console
            </Link>
          )}
          <button
            type="button"
            role="menuitem"
            onClick={async () => {
              setOpen(false);
              await logout();
              navigate('/login');
            }}
            className="flex min-h-10 w-full items-center gap-2 rounded-sm px-3 text-left text-small hover:bg-primary-soft"
          >
            <LogOut aria-hidden className="h-4 w-4" /> Log out
          </button>
        </div>
      )}
    </div>
  );
}
