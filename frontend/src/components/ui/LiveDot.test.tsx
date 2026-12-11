import { render, screen } from '@testing-library/react';
import { LiveDot } from './LiveDot';

describe('LiveDot', () => {
  it.each([
    ['connected', 'Live', 'bg-success'],
    ['reconnecting', 'Reconnecting', 'bg-warning'],
    ['offline', 'Offline', 'bg-danger'],
  ] as const)('%s shows the word "%s" next to a %s dot', (status, word, color) => {
    render(<LiveDot status={status} />);
    const el = screen.getByRole('status');
    expect(el).toHaveTextContent(word);
    expect(el).toHaveAttribute('data-status', status);
    expect(el.querySelector('[aria-hidden]')).toHaveClass(color);
  });

  it('can hide the word visually but keeps it for screen readers', () => {
    render(<LiveDot status="connected" showLabel={false} />);
    expect(screen.getByText('Live')).toHaveClass('sr-only');
  });

  it('pulses while reconnecting', () => {
    render(<LiveDot status="reconnecting" />);
    expect(screen.getByRole('status').querySelector('[aria-hidden]')).toHaveClass('animate-pulse');
  });
});
