import { useTheme } from '@mui/material/styles';
import useMediaQuery from '@mui/material/useMediaQuery';

/** Video cards per row at each screen width, for every video grid here. */
const COLUMNS = { xs: 2, sm: 3, md: 4 } as const;

/** gridTemplateColumns for `count` equal columns. */
export const columnsTemplate = (count: number) => `repeat(${String(count)}, minmax(0, 1fr))`;

/** gridTemplateColumns for a grid drawn whole (VideoGrid, the skeleton). */
export const GRID_COLUMNS = {
  xs: columnsTemplate(COLUMNS.xs),
  sm: columnsTemplate(COLUMNS.sm),
  md: columnsTemplate(COLUMNS.md),
};

/** Cards per row now, for a grid that lays out its own rows (VirtualVideoGrid). */
export function useColumns(): number {
  const theme = useTheme();
  const wide = useMediaQuery(theme.breakpoints.up('md'));
  const medium = useMediaQuery(theme.breakpoints.up('sm'));

  if (wide) return COLUMNS.md;
  return medium ? COLUMNS.sm : COLUMNS.xs;
}
