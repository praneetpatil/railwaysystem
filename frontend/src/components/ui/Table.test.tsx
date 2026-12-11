import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Table, type Column } from './Table';

interface Row {
  id: number;
  train: string;
  fare: number;
}
const rows: Row[] = [
  { id: 1, train: 'Mysuru Express', fare: 300 },
  { id: 2, train: 'Karnataka Express', fare: 120 },
  { id: 3, train: 'Rani Chennamma', fare: 210 },
];
const columns: Column<Row>[] = [
  { key: 'train', header: 'Train', sortValue: (r) => r.train },
  {
    key: 'fare',
    header: 'Fare',
    sortValue: (r) => r.fare,
    align: 'right',
    cell: (r) => `₹${r.fare}`,
  },
  { key: 'id', header: 'Id' },
];

const order = () =>
  within(screen.getByRole('table'))
    .getAllByRole('row')
    .slice(1)
    .map((r) => within(r).getAllByRole('cell')[0]!.textContent);

describe('Table', () => {
  it('renders headers, rows and custom cells', () => {
    render(<Table columns={columns} rows={rows} rowKey={(r) => r.id} caption="Trains" />);
    expect(screen.getByRole('table', { name: 'Trains' })).toBeInTheDocument();
    expect(screen.getAllByRole('columnheader')).toHaveLength(3);
    expect(screen.getByText('₹300')).toBeInTheDocument();
    expect(order()).toEqual(['Mysuru Express', 'Karnataka Express', 'Rani Chennamma']);
  });

  it('has a sticky header', () => {
    render(<Table columns={columns} rows={rows} rowKey={(r) => r.id} />);
    expect(document.querySelector('thead')).toHaveClass('sticky', 'top-0');
  });

  it('sorts ascending, then descending, then back to the original order, with aria-sort', async () => {
    render(<Table columns={columns} rows={rows} rowKey={(r) => r.id} />);
    const fareHeader = screen.getByRole('columnheader', { name: /Fare/ });
    expect(fareHeader).toHaveAttribute('aria-sort', 'none');
    await userEvent.click(within(fareHeader).getByRole('button'));
    expect(order()).toEqual(['Karnataka Express', 'Rani Chennamma', 'Mysuru Express']);
    expect(fareHeader).toHaveAttribute('aria-sort', 'ascending');
    await userEvent.click(within(fareHeader).getByRole('button'));
    expect(order()).toEqual(['Mysuru Express', 'Rani Chennamma', 'Karnataka Express']);
    expect(fareHeader).toHaveAttribute('aria-sort', 'descending');
    await userEvent.click(within(fareHeader).getByRole('button'));
    expect(order()).toEqual(['Mysuru Express', 'Karnataka Express', 'Rani Chennamma']);
  });

  it('only sortable columns have a sort button', () => {
    render(<Table columns={columns} rows={rows} rowKey={(r) => r.id} />);
    expect(
      within(screen.getByRole('columnheader', { name: 'Id' })).queryByRole('button'),
    ).toBeNull();
  });

  it('shows the empty text', () => {
    render(<Table columns={columns} rows={[]} rowKey={(r: Row) => r.id} emptyText="No trains" />);
    expect(screen.getByText('No trains')).toBeInTheDocument();
  });
});
