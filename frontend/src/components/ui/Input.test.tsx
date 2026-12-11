import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { createRef } from 'react';
import { Input } from './Input';

describe('Input', () => {
  it('connects the label and the field', async () => {
    render(<Input label="Email" />);
    const field = screen.getByLabelText('Email');
    await userEvent.type(field, 'a@b.co');
    expect(field).toHaveValue('a@b.co');
  });

  it('shows the error under the field and links it with aria-describedby', () => {
    render(<Input label="Email" error="Enter a valid email" hint="We never share it" />);
    const field = screen.getByLabelText('Email');
    const error = screen.getByText('Enter a valid email');
    expect(field).toHaveAttribute('aria-invalid', 'true');
    expect(field.getAttribute('aria-describedby')).toContain(error.id);
    expect(error).toHaveClass('text-danger');
    expect(screen.queryByText('We never share it')).toBeNull(); // the hint gives way to the error
  });

  it('shows hints and the required marker, no error state by default', () => {
    render(<Input label="Name" hint="As on your ID" required />);
    const field = screen.getByLabelText(/Name/);
    expect(field).toBeRequired();
    expect(field).not.toHaveAttribute('aria-invalid');
    expect(screen.getByText('As on your ID')).toBeInTheDocument();
  });

  it('forwards the ref (react-hook-form) and extra props', () => {
    const ref = createRef<HTMLInputElement>();
    render(<Input label="Phone" ref={ref} placeholder="9876543210" disabled />);
    expect(ref.current).toBeInstanceOf(HTMLInputElement);
    expect(screen.getByPlaceholderText('9876543210')).toBeDisabled();
  });
});
