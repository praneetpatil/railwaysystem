import { render, screen, within } from '@testing-library/react';
import { SeatLegend } from './SeatLegend';

describe('SeatLegend', () => {
  it('lists every seat status with a text label', () => {
    render(<SeatLegend />);
    const legend = screen.getByRole('list', { name: 'Seat legend' });
    for (const label of ['Available', 'Selected', 'On hold', 'Booked', 'Not bookable']) {
      expect(within(legend).getByText(label)).toBeInTheDocument();
    }
  });

  it('never relies on colour alone: every status except Available has an icon', () => {
    render(<SeatLegend />);
    const items = screen.getAllByRole('listitem').filter((li) => li.dataset['status']);
    expect(items).toHaveLength(5);
    for (const li of items) {
      const hasIcon = li.querySelector('svg') !== null;
      expect(hasIcon).toBe(li.dataset['status'] !== 'AVAILABLE');
    }
  });

  it('explains the quota tags', () => {
    render(<SeatLegend />);
    expect(screen.getByText('Ladies')).toBeInTheDocument();
    expect(screen.getByText('Senior citizen')).toBeInTheDocument();
  });
});
