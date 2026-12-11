import { Navigate, Outlet, useLocation } from 'react-router-dom';
import type { Role } from '@/api/types';
import { ErrorState } from '@/components/ui/ErrorState';
import { Skeleton } from '@/components/ui/Skeleton';
import { useAuth } from './useAuth';

function PageSkeleton() {
  return (
    <div
      className="mx-auto flex max-w-content flex-col gap-4 p-4 md:p-8"
      role="status"
      aria-label="Loading"
    >
      <Skeleton className="h-8 w-1/3" />
      <Skeleton className="h-40 w-full" />
    </div>
  );
}

/** Only signed-in users pass; others go to /login?next=<where they were going>. */
export function RequireAuth() {
  const { status } = useAuth();
  const location = useLocation();
  if (status === 'loading') return <PageSkeleton />;
  if (status === 'anonymous') {
    return (
      <Navigate
        to={`/login?next=${encodeURIComponent(location.pathname + location.search)}`}
        replace
      />
    );
  }
  return <Outlet />;
}

/** Signed-in users with one of ``roles`` pass; others see a 403 page. */
export function RequireRole({ roles }: { roles: Role[] }) {
  const { status, hasRole } = useAuth();
  const location = useLocation();
  if (status === 'loading') return <PageSkeleton />;
  if (status === 'anonymous') {
    return (
      <Navigate
        to={`/login?next=${encodeURIComponent(location.pathname + location.search)}`}
        replace
      />
    );
  }
  if (!hasRole(...roles)) {
    return (
      <ErrorState
        title="403 - Not allowed"
        message="Your account does not have access to this page."
      />
    );
  }
  return <Outlet />;
}
