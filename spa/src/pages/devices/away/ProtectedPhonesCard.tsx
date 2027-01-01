import Button from '@mui/material/Button';
import Stack from '@mui/material/Stack';
import { DateTime } from 'luxon';
import { useTranslation } from 'react-i18next';
import { Link as RouterLink } from 'react-router';

import { type ProtectedDevice, SETUP_GUIDE } from '@/api/endpoints/awayFromHome';
import { StatusChip } from '@/components/badges';
import { EveryoneMessagesCard } from '@/components/PhoneMessages';
import { Hint, SectionCard } from '@/components/SectionCard';
import { formatRecent } from '@/datetime/format';
import { useHouseholdZone } from '@/datetime/useHouseholdZone';
import { ListRow, ListRows } from '@/components/rows/ListRow';
import { DialogButton } from '@/pages/users/DialogButton';

import { Acknowledgement } from './Acknowledgement';
import { PeerStatusChip, PeerStatusHint, PeerWhere } from './PeerStatus';
import { timeSince } from './timeSince';

/** The devices that stay filtered away from home, and whether each is. */
export function ProtectedPhonesCard({
  devices,
  on,
  canMessage,
  asOf,
}: {
  devices: ProtectedDevice[];
  /** Protection away from home is on for the household. */
  on: boolean;
  /** A phone has the OptiGate app, which shows messages. */
  canMessage: boolean;
  asOf: number;
}) {
  const { t } = useTranslation('away');
  return (
    <SectionCard
      title={t('devices.title')}
      actions={
        <Button component={RouterLink} to={SETUP_GUIDE} variant="contained" size="small">
          {t('devices.set_up')}
        </Button>
      }
    >
      <Hint>{t('intro')}</Hint>
      {!on && <Hint>{t('card.feature_off')}</Hint>}
      {devices.length === 0 ? (
        <Hint>{t('devices.empty')}</Hint>
      ) : (
        <ListRows label={t('devices.title')}>
          {devices.map((peer) => (
            <ProtectedPhone key={peer.device_id} peer={peer} on={on} asOf={asOf} />
          ))}
        </ListRows>
      )}
      <Hint>{t('devices.hint')}</Hint>
      {canMessage && (
        <div>
          <DialogButton label={t('messages.everyone_title')}>
            <EveryoneMessagesCard />
          </DialogButton>
        </div>
      )}
    </SectionCard>
  );
}

/** While protection is off nothing but that is said: the rest is only what
 *  was so when it was turned off. */
function ProtectedPhone({ peer, on, asOf }: { peer: ProtectedDevice; on: boolean; asOf: number }) {
  const { t } = useTranslation(['away', 'devices']);
  const name = peer.label ?? peer.mac_address;
  return (
    <ListRow
      actions={
        <>
          {on && <Acknowledgement peer={peer} name={name} />}
          <Button
            size="small"
            component={RouterLink}
            to={`/devices/${String(peer.device_id)}`}
            aria-label={t('devices:list.open_aria', { name })}
          >
            {t('devices:list.open')}
          </Button>
        </>
      }
    >
      <Stack direction="row" useFlexGap sx={{ gap: 1, alignItems: 'center', flexWrap: 'wrap' }}>
        <span>{name}</span>
        <Protection peer={peer} on={on} />
      </Stack>
      {on && (
        <>
          <Hint>
            <CheckIn peer={peer} asOf={asOf} />
          </Hint>
          <PeerStatusHint status={peer.status} on />
        </>
      )}
    </ListRow>
  );
}

/** "Protected" is said only of a connected phone whose app reported its VPN
 *  on and locked down. */
function Protection({ peer, on }: { peer: ProtectedDevice; on: boolean }) {
  const { t } = useTranslation('away');
  if (!on || peer.protection === 'off') {
    return <StatusChip tone="blocked" label={t('devices.not_protected')} />;
  }
  if (peer.protection === 'bypassed') {
    return <StatusChip tone="pending" label={t('devices.bypassed')} />;
  }
  if (peer.protection === 'on' && peer.status === 'connected') {
    return <StatusChip tone="allowed" label={t('devices.protected')} />;
  }
  return <PeerStatusChip status={peer.status} on />;
}

/** Where it is and when it last checked in; for one that stopped, for how
 *  long and when the parents were told. */
function CheckIn({ peer, asOf }: { peer: ProtectedDevice; asOf: number }) {
  const { t } = useTranslation('away');
  const zone = useHouseholdZone();
  const { last_handshake_at: seen, alerted_at: alerted } = peer;
  if (seen === null) return null;
  const since = timeSince(seen, asOf);
  if (peer.status !== 'not_seen') {
    return (
      <>
        <PeerWhere peer={peer} />. {t('devices.checked_in', { since })}
      </>
    );
  }
  const at = alerted && formatRecent(alerted, zone, DateTime.fromMillis(asOf));
  return (
    <>
      {t('devices.not_seen_for', { since })} {at && t('devices.alerted', { at })}
    </>
  );
}
