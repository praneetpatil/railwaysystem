import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Select } from './Select';

const options = [
  { value: 'SL', label: 'Sleeper' },
  { value: '3A', label: 'AC 3 Tier' },
];

describe('Select', () => {
  it('lists the options with an optional placeholder and reports changes', async () => {
    const onChange = vi.fn();
    render(
      <Select
        label="Class"
        options={options}
        placeholder="Choose"
        defaultValue=""
        onChange={onChange}
      />,
    );
    const select = screen.getByLabelText('Class');
    expect(screen.getByRole('option', { name: 'Choose' })).toBeDisabled();
    expect(screen.getAllByRole('option')).toHaveLength(3);
    await userEvent.selectOptions(select, '3A');
    expect(select).toHaveValue('3A');
    expect(onChange).toHaveBeenCalled();
  });

  it('shows an error', () => {
    render(<Select label="Class" options={options} error="Pick a class" />);
    expect(screen.getByLabelText('Class')).toHaveAttribute('aria-invalid', 'true');
    expect(screen.getByText('Pick a class')).toBeInTheDocument();
  });
});
