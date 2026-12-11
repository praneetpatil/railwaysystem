import { render, screen, within } from '@testing-library/react';
import { Stepper } from './Stepper';

const steps = ['Select seats', 'Passengers', 'Pay', 'Ticket'];

describe('Stepper', () => {
  it('marks only the current step with aria-current="step"', () => {
    render(<Stepper steps={steps} current={1} />);
    const items = within(screen.getByRole('navigation', { name: 'Progress' })).getAllByRole(
      'listitem',
    );
    expect(items).toHaveLength(4);
    expect(items.map((i) => i.getAttribute('aria-current'))).toEqual([null, 'step', null, null]);
  });

  it('shows a check and "(done)" for finished steps, numbers for the rest', () => {
    render(<Stepper steps={steps} current={2} />);
    expect(screen.getAllByText(/\(done\)/)).toHaveLength(2);
    const items = screen.getAllByRole('listitem');
    expect(items[0]!.querySelector('svg')).not.toBeNull();
    expect(items[3]).toHaveTextContent('4');
    expect(items[3]!.querySelector('svg')).toBeNull();
  });

  it('keeps every step label in the DOM for screen readers', () => {
    render(<Stepper steps={steps} current={0} />);
    for (const label of steps) expect(screen.getByText(label)).toBeInTheDocument();
  });
});
