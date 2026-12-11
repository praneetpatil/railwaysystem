import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { useState } from 'react';
import { Dialog } from './Dialog';

function Harness({ dismissible }: { dismissible?: boolean }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button onClick={() => setOpen(true)}>Open</button>
      <Dialog
        open={open}
        onClose={() => setOpen(false)}
        title="Cancel booking"
        description="This cannot be undone"
        {...(dismissible !== undefined ? { dismissible } : {})}
        footer={<button onClick={() => setOpen(false)}>Confirm</button>}
      >
        <input aria-label="Reason" />
      </Dialog>
    </>
  );
}

describe('Dialog', () => {
  it('is not rendered while closed', () => {
    render(<Harness />);
    expect(screen.queryByRole('dialog')).toBeNull();
  });

  it('opens as a labelled modal dialog and locks page scroll', async () => {
    render(<Harness />);
    await userEvent.click(screen.getByText('Open'));
    const dialog = screen.getByRole('dialog', { name: 'Cancel booking' });
    expect(dialog).toHaveAttribute('aria-modal', 'true');
    expect(dialog).toHaveAccessibleDescription('This cannot be undone');
    expect(document.body.style.overflow).toBe('hidden');
  });

  it('moves focus inside, traps Tab, and restores focus to the opener', async () => {
    render(<Harness />);
    const opener = screen.getByText('Open');
    await userEvent.click(opener);
    const close = screen.getByRole('button', { name: 'Close dialog' });
    expect(close).toHaveFocus(); // first focusable element
    await userEvent.tab();
    expect(screen.getByLabelText('Reason')).toHaveFocus();
    await userEvent.tab();
    expect(screen.getByRole('button', { name: 'Confirm' })).toHaveFocus();
    await userEvent.tab(); // wraps to the start
    expect(close).toHaveFocus();
    await userEvent.tab({ shift: true }); // and backwards to the end
    expect(screen.getByRole('button', { name: 'Confirm' })).toHaveFocus();

    await userEvent.keyboard('{Escape}');
    expect(screen.queryByRole('dialog')).toBeNull();
    expect(opener).toHaveFocus();
    expect(document.body.style.overflow).toBe('');
  });

  it('closes with the close button and with the backdrop (when dismissible)', async () => {
    render(<Harness />);
    await userEvent.click(screen.getByText('Open'));
    await userEvent.click(screen.getByRole('button', { name: 'Close dialog' }));
    expect(screen.queryByRole('dialog')).toBeNull();

    await userEvent.click(screen.getByText('Open'));
    const backdrop = screen.getByRole('dialog').parentElement!;
    await userEvent.pointer({ keys: '[MouseLeft]', target: backdrop });
    expect(screen.queryByRole('dialog')).toBeNull();
  });

  it('ignores the backdrop when dismissible is false but still closes on Esc', async () => {
    render(<Harness dismissible={false} />);
    await userEvent.click(screen.getByText('Open'));
    await userEvent.pointer({
      keys: '[MouseLeft]',
      target: screen.getByRole('dialog').parentElement!,
    });
    expect(screen.getByRole('dialog')).toBeInTheDocument();
    await userEvent.keyboard('{Escape}');
    expect(screen.queryByRole('dialog')).toBeNull();
  });
});
