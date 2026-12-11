import {
  Activity,
  AlertTriangle,
  GitMerge,
  LayoutList,
  PanelLeftClose,
  PanelLeftOpen,
  ShieldCheck,
  SlidersHorizontal,
  type LucideIcon,
} from 'lucide-react';
import { useState } from 'react';
import { Link, NavLink, Outlet } from 'react-router-dom';
import { Badge } from '@/components/ui/Badge';
import { LiveDot, type LiveStatus } from '@/components/ui/LiveDot';
import { cn } from '@/lib/cn';
import { ThemeToggle } from './ThemeToggle';
import { UserMenu } from './UserMenu';

interface Item {
  to: string;
  label: string;
  icon: LucideIcon;
}

const ITEMS: Item[] = [
  { to: '/admin/runs', label: 'Runs & Seats', icon: LayoutList },
  { to: '/admin/strategy', label: 'Strategy', icon: SlidersHorizontal },
  { to: '/admin/metrics', label: 'Live Metrics', icon: Activity },
  { to: '/admin/alerts', label: 'Alerts', icon: AlertTriangle },
  { to: '/admin/deadlocks', label: 'Deadlocks', icon: GitMerge },
  { to: '/admin/invariants', label: 'Invariants', icon: ShieldCheck },
];

export interface AdminShellProps {
  /** Live connection state shown in the top bar (wired to the WebSocket in 14D). */
  connection?: LiveStatus;
}

/** Admin layout: collapsible left sidebar, environment badge and connection dot in the top bar. */
export function AdminShell({ connection = 'offline' }: AdminShellProps) {
  const [collapsed, setCollapsed] = useState(false);
  const env = import.meta.env.PROD ? 'PROD' : 'DEV';
  return (
    <div className="flex min-h-screen bg-bg">
      <aside
        aria-label="Admin navigation"
        className={cn(
          'sticky top-0 flex h-screen shrink-0 flex-col border-r border-border bg-surface transition-[width] duration-panel',
          collapsed ? 'w-16' : 'w-60',
        )}
      >
        <Link
          to="/admin"
          className="flex h-14 items-center px-4 text-h2 font-semibold text-primary"
        >
          {collapsed ? 'R' : 'RailSeat Admin'}
        </Link>
        <nav className="flex flex-1 flex-col gap-1 p-2">
          {ITEMS.map(({ to, label, icon: Icon }) => (
            <NavLink
              key={to}
              to={to}
              title={collapsed ? label : undefined}
              aria-label={collapsed ? label : undefined}
              className={({ isActive }) =>
                cn(
                  'flex min-h-11 items-center gap-3 rounded-md px-3 text-small font-medium hover:bg-primary-soft',
                  isActive ? 'bg-primary-soft text-primary' : 'text-text-muted',
                  collapsed && 'justify-center px-0',
                )
              }
            >
              <Icon aria-hidden className="h-5 w-5 shrink-0" />
              {!collapsed && label}
            </NavLink>
          ))}
        </nav>
        <button
          type="button"
          onClick={() => setCollapsed((c) => !c)}
          aria-expanded={!collapsed}
          aria-label={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
          className="m-2 flex min-h-11 items-center justify-center gap-2 rounded-md text-small text-text-muted hover:bg-primary-soft"
        >
          {collapsed ? (
            <PanelLeftOpen aria-hidden className="h-5 w-5" />
          ) : (
            <>
              <PanelLeftClose aria-hidden className="h-5 w-5" /> Collapse
            </>
          )}
        </button>
      </aside>
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-30 flex h-14 items-center gap-3 border-b border-border bg-surface/95 px-4 backdrop-blur">
          <Badge variant={env === 'PROD' ? 'WL' : 'info'} aria-label={`Environment ${env}`}>
            {env}
          </Badge>
          <LiveDot status={connection} />
          <div className="ml-auto flex items-center gap-2">
            <ThemeToggle />
            <UserMenu />
          </div>
        </header>
        <main className="p-4 md:p-8">
          <Outlet />
        </main>
      </div>
    </div>
  );
}
