import { render, screen } from '@testing-library/react';
import { Ticket } from 'lucide-react';
import { EmptyState } from './EmptyState';

describe('EmptyState', () => {
  it('shows icon, title, one line of help and an action', () => {
    render(
      <EmptyState
        icon={Ticket}
        title="No bookings yet"
        description="Your tickets will appear here."
        action={<button>Search trains</button>}
      />,
    );
    expect(screen.getByRole('heading', { name: 'No bookings yet' })).toBeInTheDocument();
    expect(screen.getByText('Your tickets will appear here.')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Search trains' })).toBeInTheDocument();
  });

  it('works with only a title', () => {
    render(<EmptyState title="Nothing here" />);
    expect(screen.getByText('Nothing here')).toBeInTheDocument();
    expect(screen.queryByRole('button')).toBeNull();
  });
});
