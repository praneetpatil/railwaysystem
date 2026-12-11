import { act, render, screen } from '@testing-library/react';
import { CountdownTimer, formatClock } from './CountdownTimer';

const NOW = new Date('2026-12-01T10:00:00Z');

function inSeconds(s: number): string {
  return new Date(NOW.getTime() + s * 1000).toISOString();
}

describe('CountdownTimer', () => {
  beforeEach(() => {
    vi.useFakeTimers();
    vi.setSystemTime(NOW);
  });
  afterEach(() => vi.useRealTimers());

  const advance = (ms: number) => act(() => void vi.advanceTimersByTime(ms));

  it('formats m:ss', () => {
    expect(formatClock(600)).toBe('10:00');
    expect(formatClock(59)).toBe('0:59');
    expect(formatClock(-3)).toBe('0:00');
  });

  it('counts down every second', () => {
    render(<CountdownTimer expiresAt={inSeconds(600)} />);
    expect(screen.getByRole('timer')).toHaveTextContent('10:00');
    advance(5000);
    expect(screen.getByRole('timer')).toHaveTextContent('9:55');
  });

  it('turns amber at 2:00 and red at 0:59', () => {
    render(<CountdownTimer expiresAt={inSeconds(200)} />);
    const timer = screen.getByRole('timer');
    expect(timer).toHaveAttribute('data-tone', 'normal');
    advance(80_000); // 2:00 left
    expect(timer).toHaveTextContent('2:00');
    expect(timer).toHaveAttribute('data-tone', 'amber');
    advance(61_000); // 0:59 left
    expect(timer).toHaveTextContent('0:59');
    expect(timer).toHaveAttribute('data-tone', 'red');
    expect(timer).toHaveClass('text-danger');
  });

  it('warns once at 1:00 and expires once at 0:00', () => {
    const onWarning = vi.fn();
    const onExpire = vi.fn();
    render(<CountdownTimer expiresAt={inSeconds(65)} onWarning={onWarning} onExpire={onExpire} />);
    expect(onWarning).not.toHaveBeenCalled();
    advance(5_000);
    expect(onWarning).toHaveBeenCalledTimes(1);
    expect(screen.getByText('1 minute left to pay')).toBeInTheDocument();
    advance(30_000);
    expect(onWarning).toHaveBeenCalledTimes(1);
    expect(onExpire).not.toHaveBeenCalled();
    advance(35_000);
    expect(onExpire).toHaveBeenCalledTimes(1);
    expect(screen.getByRole('timer')).toHaveTextContent('0:00');
    expect(screen.getByText('Time expired')).toBeInTheDocument();
    advance(10_000);
    expect(onExpire).toHaveBeenCalledTimes(1);
  });

  it('is already expired when the deadline has passed', () => {
    const onExpire = vi.fn();
    render(<CountdownTimer expiresAt={inSeconds(-10)} onExpire={onExpire} />);
    expect(screen.getByRole('timer')).toHaveTextContent('0:00');
    expect(onExpire).toHaveBeenCalledTimes(1);
  });

  it('corrects for a device clock that differs from the server clock', () => {
    // the device is 30 s behind the server, so the hold really has 30 s less
    render(<CountdownTimer expiresAt={inSeconds(300)} serverOffsetMs={30_000} />);
    expect(screen.getByRole('timer')).toHaveTextContent('4:30');
  });
});
