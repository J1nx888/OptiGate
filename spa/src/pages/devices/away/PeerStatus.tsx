import { useTranslation } from 'react-i18next';

import { AWAY_PATH, type PeerStatus, type ProtectedDevice } from '@/api/endpoints/awayFromHome';
import { AppLink } from '@/components/AppLink';
import { StatusChip, type StatusTone } from '@/components/badges';
import { Hint } from '@/components/SectionCard';

const TONE: Record<PeerStatus, StatusTone> = {
  connected: 'allowed',
  not_seen: 'blocked',
  vpn_off: 'pending',
  pending: 'neutral',
};

/** A protected device's status (internal #214). `on`: protection away from home
 *  is; while it is off the status is only the last one there was. */
export function PeerStatusChip({ status, on }: { status: PeerStatus; on: boolean }) {
  const { t } = useTranslation('away');
  if (!on) return <StatusChip tone="blocked" label={t('devices.not_protected')} />;
  return <StatusChip tone={TONE[status]} label={t(`status.${status}`)} />;
}

/** Why no device is protected away from home, and where to change that. */
export function AwayOffHint() {
  const { t } = useTranslation('away');
  return (
    <Hint>
      {t('card.feature_off')} <AppLink to={AWAY_PATH}>{t('card.open_page')}</AppLink>
    </Hint>
  );
}

/** What a status means and what to do; nothing while Connected. */
export function PeerStatusHint({ status, on }: { status: PeerStatus; on: boolean }) {
  const { t } = useTranslation('away');
  if (!on) return <AwayOffHint />;
  if (status === 'connected') return null;
  return <Hint>{t(`explain.${status}`)}</Hint>;
}

/** At home or away, from where its tunnel connects; unknown until it has
 *  connected once. */
export function PeerWhere({ peer }: { peer: ProtectedDevice }) {
  const { t } = useTranslation('away');
  if (peer.last_handshake_at === null) return <>{t('where.unknown')}</>;
  return <>{t(peer.at_home ? 'where.home' : 'where.away')}</>;
}
