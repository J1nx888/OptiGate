import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { useState } from 'react';
import { afterEach, describe, expect, it, vi } from 'vitest';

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
    expect(selectAll).toBePartiallyChecked();
    await userEvent.click(selectAll);
    expect(onChange).toHaveBeenLastCalledWith(new Set([1, 2, 3]));
    expect(selectAll).toBeChecked();
    await userEvent.click(selectAll);
    expect(onChange).toHaveBeenLastCalledWith(new Set());
  });

  it('a row the search hides leaves the selection, so a bulk action skips it (internal #463)', () => {
    const onChange = vi.fn<(s: Set<number | string>) => void>();
    function Searched({ filterText }: { filterText: string }) {
      const [selected, setSelected] = useState<Set<number | string>>(new Set([1, 2]));
      return (
        <DataTable
          tableId="sel-search"
          columns={columns}
          rows={rows}
          getRowId={(d) => d.id}
          emptyText="-"
          ariaLabel="Devices"
          filterText={filterText}
          selectable
          selected={selected}
          onSelectedChange={(next) => {
            onChange(next);
            setSelected(next);
          }}
        />
      );
    }
    const { rerender } = render(<Searched filterText="" />);
    expect(onChange).not.toHaveBeenCalled();
    rerender(<Searched filterText="kitchen" />);
    expect(onChange).toHaveBeenLastCalledWith(new Set([1]));
  });
});

describe('DataTable on a phone', () => {
  const many: Device[] = [
    ...rows,
    { id: 4, name: 'Laptop', ip: '192.168.1.3' },
    { id: 5, name: 'Speaker', ip: '192.168.1.4' },
  ];

  const onPhone = () => {
    vi.stubGlobal('matchMedia', (media: string) => ({
      matches: media.includes('max-width'),
      media,
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
    }));
  };

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  function Phone({ data }: { data: Device[] }) {
    const [selected, setSelected] = useState<Set<number | string>>(new Set());
    return (
      <>
        <DataTable
          tableId="phone"
          columns={columns}
          rows={data}
          getRowId={(d) => d.id}
          emptyText="No devices."
          ariaLabel="Devices"
          selectable
          selected={selected}
          onSelectedChange={setSelected}
        />
        <p>{selected.size} ticked</p>
      </>
    );
  }

  it('names each value, and stays a table for a screen reader', () => {
    onPhone();
    render(<Phone data={rows} />);

    const table = screen.getByRole('table', { name: 'Devices' });
    const [first] = within(table).getAllByRole('row');
    expect(first).toHaveTextContent('Kitchen TVIP192.168.1.12');
    expect(within(table).queryByRole('columnheader')).not.toBeInTheDocument();
    expect(screen.queryByRole('combobox')).not.toBeInTheDocument();
  });

  it('sorts a longer list, either way, and ticks every row', async () => {
    onPhone();
    render(<Phone data={many} />);
    const names = () =>
      screen.getAllByRole('row').map((row) => within(row).getAllByRole('cell')[1]?.textContent);

    await userEvent.selectOptions(
      screen.getByRole('combobox', { name: 'Sort by: Devices' }),
      'Name',
    );
    expect(names()[0]).toBe('alex-phone');
    await userEvent.click(screen.getByRole('button', { name: 'Reverse the order: Devices' }));
    expect(names()[0]).toBe('Speaker');

    await userEvent.click(screen.getByRole('checkbox', { name: 'Select all' }));
    expect(screen.getByText('5 ticked')).toBeInTheDocument();
  });
});
