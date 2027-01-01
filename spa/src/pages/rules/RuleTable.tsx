import Button from '@mui/material/Button';
import Typography from '@mui/material/Typography';
import type { ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { Link as RouterLink } from 'react-router';

import { type Column, DataTable } from '@/components/DataTable';
import { Hint } from '@/components/SectionCard';

/** One rule as every tab shows it. */
export interface RuleRow {
  id: number | string;
  name: ReactNode;
  /** The name as plain text, to sort and find it by. */
  title: string;
  /** What it does, in words. */
  says: ReactNode;
  /** Who it applies to, by name. */
  who: string;
  /** Its own page. */
  to: string;
}

export interface RuleSelection {
  selected: ReadonlySet<number | string>;
  onChange: (selected: Set<number | string>) => void;
}

/** The rows of a Rules tab: a rule's name with what it does under it, who
 *  it applies to, and Open. Tick boxes only with a `selection`. */
export function RuleTable({
  tableId,
  label,
  nameHeader,
  rows,
  emptyText,
  filterText,
  selection,
}: {
  tableId: string;
  label: string;
  nameHeader: string;
  rows: RuleRow[];
  emptyText: string;
  filterText?: string;
  selection?: RuleSelection;
}) {
  const { t } = useTranslation('rules');
  const columns: Column<RuleRow>[] = [
    {
      id: 'name',
      header: nameHeader,
      cell: (row) => (
        <>
          <Typography component="span" sx={{ fontWeight: 600 }}>
            {row.name}
          </Typography>
          <Hint component="div">{row.says}</Hint>
        </>
      ),
      sortKind: 'text',
      sortValue: (row) => row.title,
      filterValue: (row) => row.title,
    },
    {
      id: 'who',
      header: t('applies_to'),
      cell: (row) => row.who,
      sortKind: 'text',
      sortValue: (row) => row.who,
    },
    {
      id: 'open',
      header: '',
      align: 'right',
      cell: (row) => (
        <Button
          size="small"
          component={RouterLink}
          to={row.to}
          aria-label={t('open_named', { name: row.title })}
        >
          {t('open')}
        </Button>
      ),
    },
  ];
  return (
    <DataTable
      tableId={tableId}
      ariaLabel={label}
      columns={columns}
      rows={rows}
      getRowId={(row) => row.id}
      emptyText={emptyText}
      {...(filterText !== undefined && { filterText })}
      {...(selection && {
        selectable: true,
        selected: selection.selected,
        onSelectedChange: selection.onChange,
      })}
    />
  );
}
