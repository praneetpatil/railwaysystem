import { TriangleAlert } from 'lucide-react';
import { Button } from './Button';

export interface ErrorStateProps {
  title?: string;
  message: string;
  /** When given a "Retry" button is shown. */
  onRetry?: () => void;
}

export function ErrorState({ title = 'Something went wrong', message, onRetry }: ErrorStateProps) {
  return (
    <div role="alert" className="flex flex-col items-center gap-3 px-4 py-12 text-center">
      <span className="rounded-full bg-danger/10 p-3 text-danger">
        <TriangleAlert aria-hidden className="h-6 w-6" />
      </span>
      <h2 className="text-h2">{title}</h2>
      <p className="max-w-md text-small text-text-muted">{message}</p>
      {onRetry && (
        <Button variant="secondary" onClick={onRetry}>
          Retry
        </Button>
      )}
    </div>
  );
}
