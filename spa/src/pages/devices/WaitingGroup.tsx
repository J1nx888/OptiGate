import Checkbox from '@mui/material/Checkbox';
import Table from '@mui/material/Table';
import TableBody from '@mui/material/TableBody';
import TableCell from '@mui/material/TableCell';
import TableHead from '@mui/material/TableHead';
import TableRow from '@mui/material/TableRow';
import Typography from '@mui/material/Typography';
import { useTranslation } from 'react-i18next';

import { HalfTickCheckbox } from '@/components/HalfTickCheckbox';

import { AppName, type NamedApp } from './AppName';

/** One group of waiting apps: a tick box per app, the whole row ticks it,
 *  and the header ticks the group. */
export function WaitingGroup<A extends NamedApp>({
  title,
  label,
  apps,
  idOf,
  ticked,
  onTick,
}: {
  title: string;
  label: string;
  apps: A[];
  /** What tells one app's tick from another's. */
  idOf: (app: A) => string;
  ticked: Set<string>;
  onTick: (ids: string[], on: boolean) => void;
}) {
  const { t } = useTranslation('away');
  const count = apps.filter((app) => ticked.has(idOf(app))).length;
  const all = count === apps.length;

  return (
    <Table size="small" aria-label={label}>
      <TableHead>
        <TableRow>
          <TableCell padding="checkbox">
            <HalfTickCheckbox
              all={all}
              some={count > 0}
              label={t('apps.tick_all', { group: title })}
              onChange={() => {
                onTick(apps.map(idOf), !all);
              }}
            />
          </TableCell>
          <TableCell>
            <Typography variant="subtitle2" component="span">
              {title}
            </Typography>
          </TableCell>
        </TableRow>
      </TableHead>
      <TableBody>
        {apps.map((app) => {
          const id = idOf(app);
          const on = ticked.has(id);
          return (
            <TableRow
              key={id}
              hover
              selected={on}
              onClick={() => {
                onTick([id], !on);
              }}
              sx={{ cursor: 'pointer' }}
            >
              <TableCell padding="checkbox">
                <Checkbox checked={on} slotProps={{ input: { 'aria-label': app.label } }} />
              </TableCell>
              <TableCell>
                <AppName app={app} />
              </TableCell>
            </TableRow>
          );
        })}
      </TableBody>
    </Table>
  );
}
