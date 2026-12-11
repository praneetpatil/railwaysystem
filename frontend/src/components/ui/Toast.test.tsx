import { render, screen } from '@testing-library/react';
import { act } from 'react';
import { applyTheme } from '@/lib/theme';
import { notify, Toaster } from './Toast';

describe('Toast', () => {
  it('shows a toast for every kind of server result', async () => {
    render(<Toaster />);
    act(() => {
      notify.success('Seats held');
      notify.error('Payment failed');
      notify.info('Live updates on');
      notify.warning('1 minute left to pay');
    });
    for (const text of [
      'Seats held',
      'Payment failed',
      'Live updates on',
      '1 minute left to pay',
    ]) {
      expect(await screen.findByText(text)).toBeInTheDocument();
    }
  });

  it('follows the dark theme', async () => {
    applyTheme('dark');
    render(<Toaster />);
    act(() => {
      notify.success('Dark toast');
    });
    await screen.findByText('Dark toast');
    expect(document.querySelector('[data-sonner-toaster]')).toHaveAttribute('data-theme', 'dark');
  });
});
