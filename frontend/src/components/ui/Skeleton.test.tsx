import { render, screen } from '@testing-library/react';
import { Skeleton, SkeletonText } from './Skeleton';

describe('Skeleton', () => {
  it('is hidden from assistive technology and pulses', () => {
    render(<Skeleton className="h-4 w-10" />);
    const s = screen.getByTestId('skeleton');
    expect(s).toHaveAttribute('aria-hidden', 'true');
    expect(s).toHaveClass('animate-pulse', 'motion-reduce:animate-none');
  });

  it('SkeletonText renders the requested number of lines inside a loading status', () => {
    render(<SkeletonText lines={4} />);
    expect(screen.getByRole('status', { name: 'Loading' })).toBeInTheDocument();
    expect(screen.getAllByTestId('skeleton')).toHaveLength(4);
  });
});
