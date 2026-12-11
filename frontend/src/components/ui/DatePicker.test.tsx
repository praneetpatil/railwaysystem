import { render, screen } from '@testing-library/react';
import { DatePicker, toDateInput } from './DatePicker';

describe('DatePicker', () => {
  it('is a native date input limited to today ... today + 60 days', () => {
    render(<DatePicker label="Journey date" today={new Date(2026, 11, 1)} />);
    const input = screen.getByLabelText('Journey date');
    expect(input).toHaveAttribute('type', 'date');
    expect(input).toHaveAttribute('min', '2026-12-01');
    expect(input).toHaveAttribute('max', '2027-01-30');
  });

  it('supports another window (e.g. date of birth: only the past)', () => {
    render(<DatePicker label="Date" maxDaysAhead={0} today={new Date(2026, 0, 5)} />);
    expect(screen.getByLabelText('Date')).toHaveAttribute('max', '2026-01-05');
  });

  it('formats dates in local time', () => {
    expect(toDateInput(new Date(2026, 2, 9))).toBe('2026-03-09');
  });
});
