import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Berth } from './Berth';

const base = { coachLabel: 'S1', number: 23, type: 'LB' } as const;

describe('Berth', () => {
  it('has a descriptive aria-label', () => {
    render(<Berth {...base} status="AVAILABLE" />);
    expect(
      screen.getByRole('button', { name: 'Coach S1 berth 23, lower berth, available' }),
    ).toBeInTheDocument();
  });

  it.each([
    ['SU', 'side upper berth'],
    ['UB', 'upper berth'],
    ['WS', 'window seat'],
  ])('names type %s as "%s"', (type, name) => {
    render(<Berth {...base} type={type} status="AVAILABLE" />);
    expect(screen.getByRole('button', { name: new RegExp(name) })).toBeInTheDocument();
  });

  it('toggles selection and reports aria-pressed', async () => {
    const onToggle = vi.fn();
    const { rerender } = render(<Berth {...base} status="AVAILABLE" onToggle={onToggle} />);
    const button = screen.getByRole('button');
    expect(button).toHaveAttribute('aria-pressed', 'false');
    await userEvent.click(button);
    expect(onToggle).toHaveBeenCalledTimes(1);

    rerender(<Berth {...base} status="AVAILABLE" selected onToggle={onToggle} />);
    expect(button).toHaveAttribute('aria-pressed', 'true');
    expect(button).toHaveAttribute('data-status', 'SELECTED');
    expect(button).toHaveAccessibleName('Coach S1 berth 23, lower berth, selected');
    await userEvent.click(button); // a selected berth can be deselected
    expect(onToggle).toHaveBeenCalledTimes(2);
  });

  it.each([
    ['HELD', 'on hold'],
    ['BOOKED', 'booked'],
    ['BLOCKED', 'not bookable'],
  ] as const)('%s berths cannot be selected', async (status, word) => {
    const onToggle = vi.fn();
    render(<Berth {...base} status={status} onToggle={onToggle} />);
    const button = screen.getByRole('button', { name: new RegExp(word) });
    expect(button).toHaveAttribute('aria-disabled', 'true');
    expect(button).not.toHaveAttribute('aria-pressed');
    await userEvent.click(button);
    expect(onToggle).not.toHaveBeenCalled();
  });

  it('adds an icon for every non-available status (colour is never the only signal)', () => {
    const { rerender } = render(<Berth {...base} status="AVAILABLE" />);
    expect(screen.getByRole('button').querySelector('svg')).toBeNull();
    for (const status of ['HELD', 'BOOKED', 'BLOCKED'] as const) {
      rerender(<Berth {...base} status={status} />);
      expect(screen.getByRole('button').querySelector('svg')).not.toBeNull();
    }
    rerender(<Berth {...base} status="BOOKED" />);
    expect(screen.getByRole('button').className).toContain('repeating-linear-gradient'); // diagonal stripes
  });

  it('shows L / SS quota tags and the pulse animation', () => {
    const { rerender } = render(<Berth {...base} status="AVAILABLE" quota="LD" />);
    expect(screen.getByText('L')).toBeInTheDocument();
    rerender(<Berth {...base} status="AVAILABLE" quota="SS" pulse />);
    expect(screen.getByText('SS')).toBeInTheDocument();
    expect(screen.getByRole('button')).toHaveClass('animate-pulse-ring');
    rerender(<Berth {...base} status="AVAILABLE" quota="GN" />);
    expect(screen.queryByText('L')).toBeNull();
  });
});
