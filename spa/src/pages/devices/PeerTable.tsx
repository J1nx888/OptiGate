import Table from '@mui/material/Table';
import TableBody from '@mui/material/TableBody';
import TableCell from '@mui/material/TableCell';
import TableRow from '@mui/material/TableRow';
import type { ReactNode } from 'react';
import { useTranslation } from 'react-i18next';

import type { ProtectedDevice } from '@/api/endpoints/awayFromHome';
import { Timestamp } from '@/components/Timestamp';
import { PeerWhere } from './away/PeerStatus';

/** A protected device's connection to OptiGate. */
export function PeerTable({ peer }: { peer: ProtectedDevice }) {
  const { t } = useTranslation('away');
  const rows: [string, ReactNode][] = [
    [t('card.last_seen'), <Timestamp value={peer.last_handshake_at} empty={t('card.never')} />],
    [t('card.where'), <PeerWhere peer={peer} />],
    [t('card.address'), peer.address],
    [t('card.alert'), t(peer.alerted_at ? 'card.alert_open' : 'card.no_alert')],
  ];
  return (
    <Table size="small" aria-label={t('card.aria')} sx={{ maxWidth: 520 }}>
      <TableBody>
        {rows.map(([label, value]) => (
          <TableRow key={label}>
            <TableCell component="th" scope="row">
              {label}
            </TableCell>
            <TableCell>{value}</TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  );
}
