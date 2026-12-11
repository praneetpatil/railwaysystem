import { render, screen } from '@testing-library/react';
import { Card } from './Card';

describe('Card', () => {
  it('renders children with the card styling', () => {
    render(<Card data-testid="c">Hello</Card>);
    const card = screen.getByTestId('c');
    expect(card).toHaveTextContent('Hello');
    expect(card).toHaveClass('rounded-lg', 'border', 'bg-surface', 'shadow-card');
  });

  it('supports padding sizes and extra classes', () => {
    render(
      <>
        <Card data-testid="none" padding="none" className="extra" />
        <Card data-testid="sm" padding="sm" />
      </>,
    );
    expect(screen.getByTestId('none')).toHaveClass('extra');
    expect(screen.getByTestId('none')).not.toHaveClass('p-3');
    expect(screen.getByTestId('sm')).toHaveClass('p-3');
  });
});
