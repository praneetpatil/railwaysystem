import { render, screen } from '@testing-library/react';
import { Activity } from 'lucide-react';
import { StatCard } from './StatCard';

describe('StatCard', () => {
  it('shows label, value and hint', () => {
    render(<StatCard label="Throughput" value="42.5" hint="last 15 min" icon={Activity} />);
    expect(screen.getByText('Throughput')).toBeInTheDocument();
    expect(screen.getByText('42.5')).toHaveClass('font-mono');
    expect(screen.getByText('last 15 min')).toBeInTheDocument();
  });

  it('colours the value by tone', () => {
    render(
      <>
        <StatCard label="Aborts" value={3} tone="danger" />
        <StatCard label="Holds" value={9} tone="success" />
      </>,
    );
    expect(screen.getByText('3')).toHaveClass('text-danger');
    expect(screen.getByText('9')).toHaveClass('text-success');
  });
});
