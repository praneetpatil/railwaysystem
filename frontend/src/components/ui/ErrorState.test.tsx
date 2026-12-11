import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { ErrorState } from './ErrorState';

describe('ErrorState', () => {
  it('is announced as an alert with the message', () => {
    render(<ErrorState message="Could not load trains" />);
    expect(screen.getByRole('alert')).toHaveTextContent('Something went wrong');
    expect(screen.getByText('Could not load trains')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Retry' })).toBeNull();
  });

  it('offers Retry when a handler is given', async () => {
    const onRetry = vi.fn();
    render(<ErrorState title="Search failed" message="Network error" onRetry={onRetry} />);
    expect(screen.getByRole('heading', { name: 'Search failed' })).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Retry' }));
    expect(onRetry).toHaveBeenCalledTimes(1);
  });
});
