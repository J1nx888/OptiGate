import { faArrowDown, faArrowUp } from '@fortawesome/free-solid-svg-icons';
import { FontAwesomeIcon } from '@fortawesome/react-fontawesome';
import FormControlLabel from '@mui/material/FormControlLabel';
import IconButton from '@mui/material/IconButton';
import Stack from '@mui/material/Stack';
import TextField from '@mui/material/TextField';
import { useTranslation } from 'react-i18next';

import type { TableSort } from '@/stores/uiStore';

import { HalfTickCheckbox } from './HalfTickCheckbox';

interface TableCardControlsProps {
  /** The table's name, to tell two tables' controls apart. */
  label: string;
  /** What the cards can be sorted by; empty for no sorting. */
  sortable: { id: string; header: string }[];
  sort: TableSort | undefined;
  onSort: (sort: TableSort) => void;
  /** Null for a table whose rows can't be ticked. */
  ticks: { all: boolean; some: boolean; onAll: (on: boolean) => void } | null;
}

/** What a table's header row does, for a table drawn as cards. */
export function TableCardControls({
  label,
  sortable,
  sort,
  onSort,
  ticks,
}: TableCardControlsProps) {
  const { t } = useTranslation();
  if (!ticks && sortable.length === 0) return null;
  const descending = sort?.direction === 'desc';
  return (
    <Stack
      direction="row"
      useFlexGap
      sx={{
        flexWrap: 'wrap',
        gap: 1,
        alignItems: 'center',
        justifyContent: 'space-between',
        pt: 1,
      }}
    >
      {ticks && (
        <FormControlLabel
          label={t('table.select_all')}
          control={<HalfTickCheckbox all={ticks.all} some={ticks.some} onChange={ticks.onAll} />}
        />
      )}
      {sortable.length > 0 && (
        <Stack direction="row" spacing={0.5} sx={{ alignItems: 'center', ml: 'auto' }}>
          <TextField
            select
            label={t('table.sort_by')}
            value={sort?.column ?? ''}
            onChange={(e) => {
              onSort({ column: e.target.value, direction: 'asc' });
            }}
            slotProps={{
              select: { native: true },
              inputLabel: { shrink: true },
              htmlInput: { 'aria-label': t('table.sort_by_aria', { table: label }) },
            }}
            sx={{ minWidth: 140 }}
          >
            {!sort && <option value="">{t('table.unsorted')}</option>}
            {sortable.map((column) => (
              <option key={column.id} value={column.id}>
                {column.header}
              </option>
            ))}
          </TextField>
          <IconButton
            aria-label={t('table.reverse', { table: label })}
            disabled={!sort}
            onClick={() => {
              if (sort) onSort({ ...sort, direction: descending ? 'asc' : 'desc' });
            }}
          >
            <FontAwesomeIcon icon={descending ? faArrowDown : faArrowUp} size="xs" />
          </IconButton>
        </Stack>
      )}
    </Stack>
  );
}
