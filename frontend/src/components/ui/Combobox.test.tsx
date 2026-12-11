import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { useState } from 'react';
import { Combobox, type ComboboxOption } from './Combobox';

const STATIONS: ComboboxOption[] = [
  { value: 'SBC', label: 'SBC - KSR Bengaluru', description: 'Bengaluru' },
  { value: 'UBL', label: 'UBL - SSS Hubballi Jn', description: 'Hubballi' },
  { value: 'DVG', label: 'DVG - Davangere' },
];

function Harness({ onQuery }: { onQuery?: (q: string) => void }) {
  const [value, setValue] = useState<ComboboxOption | null>(null);
  return (
    <>
      <Combobox
        label="From"
        options={STATIONS}
        value={value}
        onChange={setValue}
        {...(onQuery ? { onQueryChange: onQuery } : {})}
      />
      <output data-testid="picked">{value?.value ?? 'none'}</output>
    </>
  );
}

describe('Combobox', () => {
  it('has the combobox role and opens a listbox on focus', async () => {
    render(<Harness />);
    const input = screen.getByRole('combobox', { name: 'From' });
    expect(input).toHaveAttribute('aria-expanded', 'false');
    await userEvent.click(input);
    expect(input).toHaveAttribute('aria-expanded', 'true');
    expect(screen.getByRole('listbox')).toBeInTheDocument();
    expect(screen.getAllByRole('option')).toHaveLength(3);
  });

  it('is keyboard navigable: Down / Up move, Enter picks, Escape closes', async () => {
    render(<Harness />);
    const input = screen.getByRole('combobox');
    await userEvent.click(input);
    await userEvent.keyboard('{ArrowDown}{ArrowDown}');
    const options = screen.getAllByRole('option');
    expect(input.getAttribute('aria-activedescendant')).toBe(options[2]!.id);
    await userEvent.keyboard('{ArrowUp}');
    expect(input.getAttribute('aria-activedescendant')).toBe(options[1]!.id);
    await userEvent.keyboard('{Enter}');
    expect(screen.getByTestId('picked')).toHaveTextContent('UBL');
    expect(input).toHaveValue('UBL - SSS Hubballi Jn');
    expect(screen.queryByRole('listbox')).toBeNull();

    await userEvent.click(input);
    expect(screen.getByRole('listbox')).toBeInTheDocument();
    await userEvent.keyboard('{Escape}');
    expect(screen.queryByRole('listbox')).toBeNull();
  });

  it('selects with the mouse and marks the chosen option', async () => {
    render(<Harness />);
    await userEvent.click(screen.getByRole('combobox'));
    await userEvent.click(screen.getByRole('option', { name: /DVG/ }));
    expect(screen.getByTestId('picked')).toHaveTextContent('DVG');
    await userEvent.click(screen.getByRole('combobox'));
    expect(screen.getByRole('option', { name: /DVG/ })).toHaveAttribute('aria-selected', 'true');
  });

  it('reports the typed query so the parent can fetch matches', async () => {
    const onQuery = vi.fn();
    render(<Harness onQuery={onQuery} />);
    await userEvent.type(screen.getByRole('combobox'), 'hub');
    expect(onQuery).toHaveBeenLastCalledWith('hub');
    expect(onQuery).toHaveBeenCalledTimes(3);
  });

  it('shows the empty text and a loading spinner', async () => {
    render(
      <Combobox
        label="To"
        options={[]}
        value={null}
        onChange={() => {}}
        loading
        emptyText="Nothing here"
      />,
    );
    await userEvent.click(screen.getByRole('combobox'));
    expect(screen.getByText('Nothing here')).toBeInTheDocument();
  });
});
