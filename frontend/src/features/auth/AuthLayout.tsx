import type { ReactNode } from 'react';
import { Link } from 'react-router-dom';
import { ThemeToggle } from '@/components/layout/ThemeToggle';
import { Card } from '@/components/ui/Card';

/** Centered card used by the login and register pages. */
export function AuthLayout({
  title,
  subtitle,
  children,
}: {
  title: string;
  subtitle?: string;
  children: ReactNode;
}) {
  return (
    <div className="flex min-h-screen flex-col items-center justify-center bg-bg px-4 py-8">
      <div className="absolute right-4 top-4">
        <ThemeToggle />
      </div>
      <Link to="/" className="mb-6 text-display font-semibold text-primary">
        RailSeat
      </Link>
      <Card padding="lg" className="w-full max-w-md">
        <h1 className="text-h1">{title}</h1>
        {subtitle && <p className="mt-1 text-small text-text-muted">{subtitle}</p>}
        <div className="mt-6">{children}</div>
      </Card>
    </div>
  );
}
