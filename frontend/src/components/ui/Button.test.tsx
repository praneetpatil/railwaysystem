import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Button } from './Button';

describe('Button', () => {
  it('renders, defaults to type=button and handles clicks', async () => {
    const onClick = vi.fn();
    render(<Button onClick={onClick}>Pay</Button>);
    const b = screen.getByRole('button', { name: 'Pay' });
    expect(b).toHaveAttribute('type', 'button');
    await userEvent.click(b);
    expect(onClick).toHaveBeenCalledTimes(1);
  });

  it('is at least 44px tall by default (min-h-11) and has size variants', () => {
    render(
      <>
        <Button>md</Button>
        <Button size="lg">lg</Button>
        <Button size="sm">sm</Button>
      </>,
    );
    expect(screen.getByText('md')).toHaveClass('min-h-11');
    expect(screen.getByText('lg')).toHaveClass('min-h-12');
    expect(screen.getByText('sm')).toHaveClass('min-h-9');
  });

  it('applies the variant styles', () => {
    render(
      <>
        <Button variant="primary">p</Button>
        <Button variant="secondary">s</Button>
        <Button variant="ghost">g</Button>
        <Button variant="danger">d</Button>
      </>,
    );
    expect(screen.getByText('p')).toHaveClass('bg-primary');
    expect(screen.getByText('s')).toHaveClass('border');
    expect(screen.getByText('d')).toHaveClass('bg-danger');
  });

  it('shows a spinner, sets aria-busy and blocks clicks while loading', async () => {
    const onClick = vi.fn();
    render(
      <Button loading onClick={onClick}>
        Saving
      </Button>,
    );
    const b = screen.getByRole('button', { name: 'Saving' });
    expect(b).toBeDisabled();
    expect(b).toHaveAttribute('aria-busy', 'true');
    expect(b.querySelector('svg')).not.toBeNull();
    await userEvent.click(b);
    expect(onClick).not.toHaveBeenCalled();
  });

  it('can be disabled and submits forms when type=submit', async () => {
    const onSubmit = vi.fn((e: React.FormEvent) => e.preventDefault());
    render(
      <form onSubmit={onSubmit}>
        <Button type="submit">Go</Button>
        <Button disabled>No</Button>
      </form>,
    );
    expect(screen.getByRole('button', { name: 'No' })).toBeDisabled();
    await userEvent.click(screen.getByRole('button', { name: 'Go' }));
    expect(onSubmit).toHaveBeenCalled();
  });
});
