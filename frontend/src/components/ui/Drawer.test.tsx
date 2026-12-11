import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Drawer } from './Drawer';

describe('Drawer', () => {
  it('renders a labelled modal panel with its content', () => {
    render(
      <Drawer open onClose={() => {}} title="Filters">
        <label>
          Only available <input type="checkbox" />
        </label>
      </Drawer>,
    );
    const panel = screen.getByRole('dialog', { name: 'Filters' });
    expect(panel).toHaveAttribute('aria-modal', 'true');
    expect(screen.getByLabelText('Only available')).toBeInTheDocument();
  });

  it('is empty while closed', () => {
    render(
      <Drawer open={false} onClose={() => {}} title="Filters">
        body
      </Drawer>,
    );
    expect(screen.queryByRole('dialog')).toBeNull();
  });

  it('closes with the button and with Escape', async () => {
    const onClose = vi.fn();
    render(
      <Drawer open onClose={onClose} title="Filters">
        body
      </Drawer>,
    );
    await userEvent.click(screen.getByRole('button', { name: 'Close panel' }));
    await userEvent.keyboard('{Escape}');
    expect(onClose).toHaveBeenCalledTimes(2);
  });

  it.each([
    ['left', 'justify-start'],
    ['right', 'justify-end'],
    ['bottom', 'items-end'],
  ] as const)('slides from the %s edge', (side, cls) => {
    render(
      <Drawer open onClose={() => {}} title="Panel" side={side}>
        x
      </Drawer>,
    );
    expect(screen.getByRole('dialog').parentElement).toHaveClass(cls);
  });
});
