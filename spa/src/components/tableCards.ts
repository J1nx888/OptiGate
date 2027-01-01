import type { SxProps, Theme } from '@mui/material/styles';

/** A table drawn as cards where a phone has no room for its columns: each
 *  row a card, each cell a line with its column's name. It stays one table
 *  to a screen reader, which the roles say: `display` alone can hide that. */
export const CARD_ROLES = { table: 'table', body: 'rowgroup', row: 'row', cell: 'cell' } as const;

export const CARD_TABLE: SxProps<Theme> = { display: 'block' };

/** With tick boxes, they have the first column and the lines the second. */
export const cardRow = (selectable: boolean): SxProps<Theme> => ({
  display: 'grid',
  gridTemplateColumns: selectable ? 'auto minmax(0, 1fr)' : 'minmax(0, 1fr)',
  py: 1,
  '& + &': { borderTop: 1, borderColor: 'divider' },
});

/** Level with the row's name, and under "Select all". Its cell takes
 *  `padding="none"`: the table's own checkbox padding would beat this. */
export const CARD_CHECKBOX: SxProps<Theme> = {
  gridRow: 1,
  alignSelf: 'center',
  ml: -1.25,
  border: 0,
};

/** The first column names the row; the others are "name  value" lines, one
 *  with no value left out. One without a name (the actions) takes the whole
 *  width. */
export const cardCell = (title: boolean, labelled: boolean): SxProps<Theme> => ({
  gridColumn: -2,
  display: labelled ? 'grid' : 'block',
  gridTemplateColumns: 'minmax(6rem, 35%) minmax(0, 1fr)',
  columnGap: 1,
  alignItems: 'baseline',
  px: 0,
  py: 0.5,
  border: 0,
  textAlign: 'left',
  overflowWrap: 'anywhere',
  '&:has(> div:empty)': { display: 'none' },
  ...(title && { typography: 'subtitle1', fontWeight: 600 }),
});
