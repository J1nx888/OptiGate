import Table from '@mui/material/Table';
import TableBody from '@mui/material/TableBody';
import TableCell from '@mui/material/TableCell';
import TableRow from '@mui/material/TableRow';
import { useTranslation } from 'react-i18next';

import type { DeviceRow } from '@/api/endpoints/devices';
import { Timestamp } from '@/components/Timestamp';

import { seenVia } from './status';

/** A device's addresses, who made it, what it calls itself and when the
 *  network last saw it. */
export function DeviceInfoTable({ device }: { device: DeviceRow }) {
  const { t } = useTranslation('devices');
  const dash = t('none');
  return (
    <Table size="small" aria-label={t('detail.info_aria')} sx={{ maxWidth: 520 }}>
      <TableBody>
        <TableRow>
          <TableCell component="th" scope="row">
            {t('columns.mac')}
          </TableCell>
          <TableCell>
            <code>{device.mac_address}</code>
          </TableCell>
        </TableRow>
        <TableRow>
          <TableCell component="th" scope="row">
            {t('columns.ip')}
          </TableCell>
          <TableCell>{device.current_ip ?? dash}</TableCell>
        </TableRow>
        <TableRow>
          <TableCell component="th" scope="row">
            {t('columns.maker')}
          </TableCell>
          <TableCell>{device.manufacturer ?? dash}</TableCell>
        </TableRow>
        <TableRow>
          <TableCell component="th" scope="row">
            {t('columns.hostname')}
          </TableCell>
          <TableCell>{device.current_hostname ?? dash}</TableCell>
        </TableRow>
        <TableRow>
          <TableCell component="th" scope="row">
            {t('columns.last_seen')}
          </TableCell>
          <TableCell>
            <Timestamp value={device.network_last_seen} empty={t('detail.never')} />
          </TableCell>
        </TableRow>
        <TableRow>
          <TableCell component="th" scope="row">
            {t('columns.seen_via')}
          </TableCell>
          <TableCell>{seenVia(device.binding_source, t('seen_via_dns')) ?? dash}</TableCell>
        </TableRow>
      </TableBody>
    </Table>
  );
}
