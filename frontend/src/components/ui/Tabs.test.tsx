import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Tabs } from './Tabs';

const tabs = [
  { id: 'up', label: 'Upcoming', content: <p>Upcoming list</p> },
  { id: 'past', label: 'Past', content: <p>Past list</p> },
  { id: 'can', label: 'Cancelled', content: <p>Cancelled list</p> },
];

describe('Tabs', () => {
  it('shows the first tab and wires aria attributes', () => {
    render(<Tabs tabs={tabs} />);
    const first = screen.getByRole('tab', { name: 'Upcoming' });
    expect(first).toHaveAttribute('aria-selected', 'true');
    expect(first).toHaveAttribute('tabindex', '0');
    expect(screen.getByRole('tab', { name: 'Past' })).toHaveAttribute('tabindex', '-1');
    expect(screen.getByRole('tabpanel')).toHaveTextContent('Upcoming list');
    expect(first.getAttribute('aria-controls')).toBe(screen.getByRole('tabpanel').id);
  });

  it('switches on click and reports it', async () => {
    const onChange = vi.fn();
    render(<Tabs tabs={tabs} onChange={onChange} />);
    await userEvent.click(screen.getByRole('tab', { name: 'Past' }));
    expect(screen.getByRole('tabpanel')).toHaveTextContent('Past list');
    expect(onChange).toHaveBeenCalledWith('past');
  });

  it('supports Arrow keys (wrapping), Home and End', async () => {
    render(<Tabs tabs={tabs} />);
    screen.getByRole('tab', { name: 'Upcoming' }).focus();
    await userEvent.keyboard('{ArrowRight}');
    expect(screen.getByRole('tab', { name: 'Past' })).toHaveFocus();
    await userEvent.keyboard('{End}');
    expect(screen.getByRole('tab', { name: 'Cancelled' })).toHaveAttribute('aria-selected', 'true');
    await userEvent.keyboard('{ArrowRight}');
    expect(screen.getByRole('tab', { name: 'Upcoming' })).toHaveAttribute('aria-selected', 'true');
    await userEvent.keyboard('{ArrowLeft}');
    expect(screen.getByRole('tab', { name: 'Cancelled' })).toHaveFocus();
    await userEvent.keyboard('{Home}');
    expect(screen.getByRole('tab', { name: 'Upcoming' })).toHaveFocus();
  });

  it('can be controlled', async () => {
    const onChange = vi.fn();
    render(<Tabs tabs={tabs} value="can" onChange={onChange} />);
    expect(screen.getByRole('tabpanel')).toHaveTextContent('Cancelled list');
    await userEvent.click(screen.getByRole('tab', { name: 'Past' }));
    expect(onChange).toHaveBeenCalledWith('past');
    expect(screen.getByRole('tabpanel')).toHaveTextContent('Cancelled list'); // parent has not changed value
  });
});
