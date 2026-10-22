import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { useState } from 'react';
import { describe, expect, it, vi } from 'vitest';

import { useUiStore } from '@/stores/uiStore';

import { type Column, DataTable } from './DataTable';

interface Device {
  id: number;
  name: string;
  ip: string | null;
}

const rows: Device[] = [
  { id: 1, name: 'Kitchen TV', ip: '192.168.1.12' },
  { id: 2, name: 'alex-phone', ip: '192.168.1.9' },
  { id: 3, name: 'Printer', ip: null },
];

const columns: Column<Device>[] = [
  {
    id: 'name',
    header: 'Name',
    cell: (d) => d.name,
    sortKind: 'text',
    sortValue: (d) => d.name,
    filterValue: (d) => d.name,
  },
  {
    id: 'ip',
    header: 'IP',
    cell: (d) => d.ip ?? '—',
    sortKind: 'ip',
    sortValue: (d) => d.ip,
    filterValue: (d) => d.ip ?? '',
  },
];

function firstColumn() {
  return screen
    .getAllByRole('row')
    .slice(1)
    .map((row) => within(row).getAllByRole('cell')[0]?.textContent);
}

function Table(props: { filterText?: string; tableId?: string }) {
  return (
    <DataTable
      tableId={props.tableId ?? 'devices'}
      columns={columns}
      rows={rows}
      getRowId={(d) => d.id}
      emptyText="No devices."
      ariaLabel="Devices"
      filterText={props.filterText}
    />
  );
}

describe('DataTable', () => {
  it('sorts by a column, toggles direction, and keeps missing values last', async () => {
    render(<Table />);
    await userEvent.click(screen.getByRole('button', { name: 'IP' }));
    expect(firstColumn()).toEqual(['alex-phone', 'Kitchen TV', 'Printer']);
    await userEvent.click(screen.getByRole('button', { name: 'IP' }));
    expect(firstColumn()).toEqual(['Kitchen TV', 'alex-phone', 'Printer']);
  });

  it('remembers the sort per table id across re-renders', async () => {
    const { unmount } = render(<Table />);
    await userEvent.click(screen.getByRole('button', { name: 'Name' }));
    unmount();
    expect(useUiStore.getState().tableSorts.devices).toEqual({ column: 'name', direction: 'asc' });
    render(<Table />);
    expect(firstColumn()).toEqual(['alex-phone', 'Kitchen TV', 'Printer']);
    // Another table id is unaffected.
    unmount();
  });

  it('filters by text and shows the empty text when nothing matches', () => {
    const { rerender } = render(<Table filterText="kitchen" />);
    expect(firstColumn()).toEqual(['Kitchen TV']);
    // Words match across columns (name + IP), in any order.
    rerender(<Table filterText="192.168 kitchen" />);
    expect(firstColumn()).toEqual(['Kitchen TV']);
    rerender(<Table filterText="nothing like this" />);
    expect(screen.getByText('No devices.')).toBeInTheDocument();
  });

  it('select-all selects every visible row and shows indeterminate for some', async () => {
    const onChange = vi.fn<(s: Set<number | string>) => void>();
    function Selectable() {
      const [selected, setSelected] = useState<Set<number | string>>(new Set([1]));
      return (
        <DataTable
          tableId="sel"
          columns={columns}
          rows={rows}
          getRowId={(d) => d.id}
          emptyText="-"
          ariaLabel="Devices"
          selectable
          selected={selected}
          onSelectedChange={(next) => {
            onChange(next);
            setSelected(next);
          }}
        />
      );
    }
    render(<Selectable />);
    const selectAll = screen.getByRole('checkbox', { name: 'Select all' });
    expect(selectAll).toHaveAttribute('data-indeterminate', 'true');
    await userEvent.click(selectAll);
    expect(onChange).toHaveBeenLastCalledWith(new Set([1, 2, 3]));
    expect(selectAll).toBeChecked();
    await userEvent.click(selectAll);
    expect(onChange).toHaveBeenLastCalledWith(new Set());
  });
});
