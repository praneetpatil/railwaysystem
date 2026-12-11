import { BookOpenCheck, Search, Ticket, UserRound, type LucideIcon } from 'lucide-react';
import { Link, NavLink, Outlet } from 'react-router-dom';
import { cn } from '@/lib/cn';
import { ThemeToggle } from './ThemeToggle';
import { UserMenu } from './UserMenu';

interface NavItem {
  to: string;
  label: string;
  icon: LucideIcon;
}

const NAV: NavItem[] = [
  { to: '/search', label: 'Search', icon: Search },
  { to: '/bookings', label: 'My Bookings', icon: BookOpenCheck },
  { to: '/pnr', label: 'PNR Status', icon: Ticket },
];

const TABS: NavItem[] = [
  { to: '/search', label: 'Search', icon: Search },
  { to: '/bookings', label: 'Bookings', icon: BookOpenCheck },
  { to: '/pnr', label: 'PNR', icon: Ticket },
  { to: '/account', label: 'Account', icon: UserRound },
];

/** Passenger layout: sticky top bar (md+) and a bottom tab bar on phones. */
export function PassengerShell() {
  return (
    <div className="min-h-screen bg-bg">
      <a
        href="#main"
        className="print:hidden sr-only focus:not-sr-only focus:absolute focus:left-2 focus:top-2 focus:z-50 focus:rounded-md focus:bg-surface focus:px-3 focus:py-2"
      >
        Skip to content
      </a>
      <header className="sticky top-0 z-40 border-b border-border bg-surface/95 backdrop-blur print:hidden">
        <div className="mx-auto flex h-14 max-w-content items-center gap-4 px-4 md:px-8">
          <Link to="/" className="text-h2 font-semibold text-primary">
            RailSeat
          </Link>
          <nav aria-label="Main" className="hidden flex-1 items-center gap-1 md:flex">
            {NAV.map(({ to, label, icon: Icon }) => (
              <NavLink
                key={to}
                to={to}
                className={({ isActive }) =>
                  cn(
                    'flex min-h-10 items-center gap-2 rounded-md px-3 text-small font-medium hover:bg-primary-soft',
                    isActive ? 'text-primary' : 'text-text-muted',
                  )
                }
              >
                <Icon aria-hidden className="h-4 w-4" />
                {label}
              </NavLink>
            ))}
          </nav>
          <div className="ml-auto flex items-center gap-2">
            <ThemeToggle />
            <UserMenu />
          </div>
        </div>
      </header>
      <main
        id="main"
        className="mx-auto max-w-content px-4 pb-24 pt-6 md:px-8 md:pb-10 print:max-w-none print:p-0"
      >
        <Outlet />
      </main>
      <nav
        aria-label="Tabs"
        className="fixed inset-x-0 bottom-0 z-40 grid grid-cols-4 border-t border-border bg-surface md:hidden print:hidden"
      >
        {TABS.map(({ to, label, icon: Icon }) => (
          <NavLink
            key={to}
            to={to}
            className={({ isActive }) =>
              cn(
                'flex min-h-14 flex-col items-center justify-center gap-0.5 text-caption font-medium',
                isActive ? 'text-primary' : 'text-text-muted',
              )
            }
          >
            <Icon aria-hidden className="h-5 w-5" />
            {label}
          </NavLink>
        ))}
      </nav>
    </div>
  );
}
