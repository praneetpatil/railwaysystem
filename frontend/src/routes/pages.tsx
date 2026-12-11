import { Compass, Construction, SearchX } from 'lucide-react';
import { Card } from '@/components/ui/Card';
import { SearchForm } from '@/features/search/SearchForm';
import { ButtonLink } from '@/components/ui/ButtonLink';
import { EmptyState } from '@/components/ui/EmptyState';

export function HomePage() {
  return (
    <section className="flex flex-col gap-6 py-8">
      <div>
        <h1 className="text-display">Book your next train in seconds</h1>
        <p className="mt-2 max-w-xl text-text-muted">
          Live seat maps, instant holds and clear fares.
        </p>
      </div>
      <Card className="max-w-3xl">
        <SearchForm />
      </Card>
    </section>
  );
}

/** Placeholder for pages built in later steps (14B-14D). */
export function ComingSoon({ title }: { title: string }) {
  return (
    <EmptyState
      icon={Construction}
      title={title}
      description="This page is being built and will be available soon."
      action={
        <ButtonLink to="/" variant="secondary">
          Back to home
        </ButtonLink>
      }
    />
  );
}

export function NotFoundPage() {
  return (
    <div className="flex min-h-screen items-center justify-center bg-bg">
      <EmptyState
        icon={SearchX}
        title="404 - Page not found"
        description="The page you are looking for does not exist or has moved."
        action={<ButtonLink to="/">Go to home</ButtonLink>}
      />
    </div>
  );
}

export function AdminHome() {
  return (
    <EmptyState
      icon={Compass}
      title="Admin console"
      description="Pick a section from the sidebar. The tools arrive in the next release."
    />
  );
}
