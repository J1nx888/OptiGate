import Checkbox from '@mui/material/Checkbox';
import Table from '@mui/material/Table';
import TableBody from '@mui/material/TableBody';
import TableCell from '@mui/material/TableCell';
import TableContainer from '@mui/material/TableContainer';
import TableHead from '@mui/material/TableHead';
import TableRow from '@mui/material/TableRow';
import TableSortLabel from '@mui/material/TableSortLabel';
import Typography from '@mui/material/Typography';
import { useWindowVirtualizer } from '@tanstack/react-virtual';
import { type ReactNode, useEffect, useMemo } from 'react';
import { useTranslation } from 'react-i18next';

import { usePageOffsetTop } from '@/hooks/usePageOffsetTop';
import { type TableSort, useUiStore } from '@/stores/uiStore';

import { HalfTickCheckbox } from './HalfTickCheckbox';
import { CARD_CHECKBOX, CARD_ROLES, CARD_TABLE, cardCell, cardRow } from './tableCards';
import { TableCardControls } from './TableCardControls';
import { matchesSearch, parseSearch } from './tableSearch';
import { compareSortValues, type SortKind } from './tableSort';
import { usePhoneLayout } from './usePhoneLayout';

export interface Column<T> {
  id: string;
  header: string;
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
/** Fewer cards than this are read at a glance, with nothing to sort. */
const SORTABLE_CARDS = 5;

const NO_SELECTION: ReadonlySet<number | string> = new Set();

/** Ports the legacy sort engine: type-aware (text, num, date, ip), missing
 *  values always last, sort remembered per tableId. Sorting is within the
 *  rows given (one page), the same limitation the legacy engine had. On a
 *  phone the rows are cards (tableCards.ts, internal #771). */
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

  const cards = usePhoneLayout();
  const roles = cards ? CARD_ROLES : undefined;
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
  const { getRowId, onSelectedChange } = props;

  // A row the search hides, or one that's gone, leaves the selection, so a
  // bulk action only ever acts on rows the admin can see (internal #463).
  useEffect(() => {
    if (!onSelectedChange || selected.size === 0) return;
    const shown = new Set(visible.map(getRowId));
    const kept = [...selected].filter((id) => shown.has(id));
    if (kept.length !== selected.size) onSelectedChange(new Set(kept));
  }, [visible, selected, getRowId, onSelectedChange]);
  const allChecked = allIds.length > 0 && allIds.every((id) => selected.has(id));
  const someChecked = allIds.some((id) => selected.has(id));

  const tickAll = (on: boolean) => {
    props.onSelectedChange?.(on ? new Set(allIds) : new Set());
  };

  const toggleSort = (columnId: string) => {
    const next: TableSort =
      sort?.column === columnId && sort.direction === 'asc'
        ? { column: columnId, direction: 'desc' }
        : { column: columnId, direction: 'asc' };
    setSort(props.tableId, next);
  };

  return (
    <TableContainer sx={{ overflowX: 'auto' }}>
      {cards && visible.length > 0 && (
        <TableCardControls
          label={props.ariaLabel}
          sortable={
            visible.length < SORTABLE_CARDS ? [] : columns.filter((c) => c.sortValue && c.sortKind)
          }
          sort={sort}
          onSort={(next) => {
            setSort(props.tableId, next);
          }}
          ticks={props.selectable ? { all: allChecked, some: someChecked, onAll: tickAll } : null}
        />
      )}
      <Table
        size="small"
        role={roles?.table}
        sx={cards ? CARD_TABLE : undefined}
        aria-label={props.ariaLabel}
        aria-rowcount={virtual ? visible.length + 1 : undefined}
      >
        {!cards && (
          <TableHead>
            <TableRow>
              {props.selectable && (
                <TableCell padding="checkbox">
                  <HalfTickCheckbox
                    all={allChecked}
                    some={someChecked}
                    label={t('table.select_all')}
                    onChange={tickAll}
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
        )}
        <TableBody
          ref={virtual ? measureTop : undefined}
          role={roles?.body}
          sx={cards ? CARD_TABLE : undefined}
        >
          {visible.length === 0 && (
            <TableRow role={roles?.row} sx={cards ? cardRow(false) : undefined}>
              <TableCell
                colSpan={columnCount}
                role={roles?.cell}
                sx={cards ? cardCell(false, false) : undefined}
              >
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
                role={roles?.row}
                sx={cards ? cardRow(props.selectable === true) : undefined}
              >
                {props.selectable && (
                  <TableCell
                    padding={cards ? 'none' : 'checkbox'}
                    role={roles?.cell}
                    sx={cards ? CARD_CHECKBOX : undefined}
                  >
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
                {columns.map((c, position) =>
                  cards ? (
                    <TableCell
                      key={c.id}
                      role={roles?.cell}
                      sx={cardCell(position === 0, position > 0 && c.header !== '')}
                    >
                      {position > 0 && c.header && (
                        <Typography component="span" variant="body2" color="text.secondary">
                          {c.header}
                        </Typography>
                      )}
                      <div>{c.cell(row)}</div>
                    </TableCell>
                  ) : (
                    <TableCell
                      key={c.id}
                      align={c.align}
                      sx={c.nowrap ? { whiteSpace: 'nowrap' } : undefined}
                    >
                      {c.cell(row)}
                    </TableCell>
                  ),
                )}
              </TableRow>
            );
          })}
          {spacer(spaceBelow)}
        </TableBody>
      </Table>
    </TableContainer>
  );
}
