import Checkbox from '@mui/material/Checkbox';
import Table from '@mui/material/Table';
import TableBody from '@mui/material/TableBody';
import TableCell from '@mui/material/TableCell';
import TableContainer from '@mui/material/TableContainer';
import TableHead from '@mui/material/TableHead';
import TableRow from '@mui/material/TableRow';
import TableSortLabel from '@mui/material/TableSortLabel';
import { useWindowVirtualizer } from '@tanstack/react-virtual';
import { type ReactNode, useMemo } from 'react';
import { useTranslation } from 'react-i18next';

import { usePageOffsetTop } from '@/hooks/usePageOffsetTop';
import { type TableSort, useUiStore } from '@/stores/uiStore';

import { matchesSearch, parseSearch } from './tableSearch';
import { compareSortValues, type SortKind } from './tableSort';

export interface Column<T> {
  id: string;
  header: ReactNode;
  cell: (row: T) => ReactNode;
  /** Omit to make the column unsortable. */
  sortKind?: SortKind;
  /** Raw value to sort on; defaults to nothing (unsortable). */
  sortValue?: (row: T) => string | number | null | undefined;
  /** Text used by the filter box (client-side search). */
  filterValue?: (row: T) => string;
  align?: 'left' | 'right' | 'center';
  nowrap?: boolean;
}

interface DataTableProps<T> {
  tableId: string;
  columns: Column<T>[];
  rows: T[];
  getRowId: (row: T) => number | string;
  emptyText: string;
  selectable?: boolean;
  selected?: ReadonlySet<number | string>;
  onSelectedChange?: (selected: Set<number | string>) => void;
  /** Client-side filter (legacy data-filter-table), in the syntax of
   *  `tableSearch.ts`: AND by default, `OR`, "phrases", `-exclude`. */
  filterText?: string;
  /** For a table that can be very long: draw only the rows near the
   *  screen (internal #154). Every row is still sorted, filtered and selectable. */
  virtual?: boolean;
  ariaLabel: string;
}

const ROW_HEIGHT_ESTIMATE = 45;
const OVERSCAN_ROWS = 12;

const NO_SELECTION: ReadonlySet<number | string> = new Set();

/** Ports the legacy sort engine: type-aware (text, num, date, ip), missing
 *  values always last, sort remembered per tableId. Sorting is within the
 *  rows given (one page), the same limitation the legacy engine had. */
export function DataTable<T>(props: DataTableProps<T>) {
  const { t } = useTranslation();
  const sort = useUiStore((s) => s.tableSorts[props.tableId]);
  const setSort = useUiStore((s) => s.setTableSort);
  const { rows, columns, filterText } = props;

  const visible = useMemo(() => {
    const query = parseSearch(filterText ?? '');
    let shown = rows;
    if (query.length) {
      const searchable = columns.filter((c) => c.filterValue);
      shown = shown.filter((row) =>
        matchesSearch(
          query,
          searchable.map((c) => c.filterValue?.(row) ?? ''),
        ),
      );
    }
    const column = sort ? columns.find((c) => c.id === sort.column) : undefined;
    const valueOf = column?.sortValue;
    const kind = column?.sortKind;
    if (!sort || !valueOf || !kind) return shown;
    const dir = sort.direction === 'desc' ? -1 : 1;
    return [...shown].sort((a, b) => compareSortValues(valueOf(a), valueOf(b), kind, dir));
  }, [rows, columns, filterText, sort]);

  const virtual = props.virtual === true;
  const [measureTop, top] = usePageOffsetTop();
  const virtualizer = useWindowVirtualizer({
    count: visible.length,
    estimateSize: () => ROW_HEIGHT_ESTIMATE,
    overscan: OVERSCAN_ROWS,
    scrollMargin: top,
    enabled: virtual,
  });
  const drawn = virtualizer.getVirtualItems();
  const indexes = virtual ? drawn.map((item) => item.index) : visible.map((_row, index) => index);
  // Blank space standing in for the rows above and below the drawn ones.
  const spaceAbove = virtual ? (drawn.at(0)?.start ?? top) - top : 0;
  const spaceBelow = virtual ? virtualizer.getTotalSize() - ((drawn.at(-1)?.end ?? top) - top) : 0;
  const columnCount = columns.length + (props.selectable ? 1 : 0);
  const spacer = (height: number) =>
    height > 0 && (
      <TableRow aria-hidden style={{ height }}>
        <TableCell colSpan={columnCount} sx={{ p: 0, border: 0 }} />
      </TableRow>
    );

  const allIds = visible.map(props.getRowId);
  const selected = props.selected ?? NO_SELECTION;
  const allChecked = allIds.length > 0 && allIds.every((id) => selected.has(id));
  const someChecked = allIds.some((id) => selected.has(id));

  const toggleSort = (columnId: string) => {
    const next: TableSort =
      sort?.column === columnId && sort.direction === 'asc'
        ? { column: columnId, direction: 'desc' }
        : { column: columnId, direction: 'asc' };
    setSort(props.tableId, next);
  };

  return (
    <TableContainer sx={{ overflowX: 'auto' }}>
      <Table
        size="small"
        aria-label={props.ariaLabel}
        aria-rowcount={virtual ? visible.length + 1 : undefined}
      >
        <TableHead>
          <TableRow>
            {props.selectable && (
              <TableCell padding="checkbox">
                <Checkbox
                  checked={allChecked}
                  indeterminate={someChecked && !allChecked}
                  onChange={(e) => {
                    props.onSelectedChange?.(e.target.checked ? new Set(allIds) : new Set());
                  }}
                  slotProps={{ input: { 'aria-label': t('table.select_all') } }}
                />
              </TableCell>
            )}
            {columns.map((c) => (
              <TableCell
                key={c.id}
                align={c.align}
                sortDirection={sort?.column === c.id ? sort.direction : false}
              >
                {c.sortValue && c.sortKind ? (
                  <TableSortLabel
                    active={sort?.column === c.id}
                    direction={sort?.column === c.id ? sort.direction : 'asc'}
                    onClick={() => {
                      toggleSort(c.id);
                    }}
                  >
                    {c.header}
                  </TableSortLabel>
                ) : (
                  c.header
                )}
              </TableCell>
            ))}
          </TableRow>
        </TableHead>
        <TableBody ref={virtual ? measureTop : undefined}>
          {visible.length === 0 && (
            <TableRow>
              <TableCell colSpan={columnCount}>
                <em>{props.emptyText}</em>
              </TableCell>
            </TableRow>
          )}
          {spacer(spaceAbove)}
          {indexes.map((index) => {
            const row = visible[index];
            // A row index left over from before the list got shorter.
            if (row === undefined) return null;
            const id = props.getRowId(row);
            return (
              <TableRow
                key={id}
                hover
                selected={selected.has(id)}
                ref={virtual ? virtualizer.measureElement : undefined}
                data-index={index}
                aria-rowindex={virtual ? index + 2 : undefined}
              >
                {props.selectable && (
                  <TableCell padding="checkbox">
                    <Checkbox
                      checked={selected.has(id)}
                      onChange={(e) => {
                        const next = new Set(selected);
                        if (e.target.checked) next.add(id);
                        else next.delete(id);
                        props.onSelectedChange?.(next);
                      }}
                      slotProps={{ input: { 'aria-label': t('table.select_row') } }}
                    />
                  </TableCell>
                )}
                {columns.map((c) => (
                  <TableCell
                    key={c.id}
                    align={c.align}
                    sx={c.nowrap ? { whiteSpace: 'nowrap' } : undefined}
                  >
                    {c.cell(row)}
                  </TableCell>
                ))}
              </TableRow>
            );
          })}
          {spacer(spaceBelow)}
        </TableBody>
      </Table>
    </TableContainer>
  );
}
