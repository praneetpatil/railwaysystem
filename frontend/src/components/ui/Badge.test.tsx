import { render, screen } from '@testing-library/react';
import { Badge } from './Badge';

describe('Badge', () => {
  it.each([
    ['CNF', 'CNF', 'text-success'],
    ['RAC', 'RAC', 'text-warning'],
    ['WL', 'WL', 'text-danger'],
    ['CAN', 'CAN', 'text-text-muted'],
    ['TATKAL', 'Tatkal', 'border-accent'],
  ] as const)('%s shows its own text and colour', (variant, text, cls) => {
    render(<Badge variant={variant} />);
    expect(screen.getByText(text)).toHaveClass(cls);
  });

  it('shows custom content, e.g. a queue position', () => {
    render(<Badge variant="WL">WL 23</Badge>);
    expect(screen.getByText('WL 23')).toHaveClass('text-danger');
  });

  it('has a neutral default', () => {
    render(<Badge>New</Badge>);
    expect(screen.getByText('New')).toHaveClass('border-border');
  });
});
