import Button from '@mui/material/Button';
import Stack from '@mui/material/Stack';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';

import {
  AWAY_INVALIDATE,
  awayApi,
  type DeviceAway,
  type IssuedConfig,
} from '@/api/endpoints/awayFromHome';
import { useRemote } from '@/auth/useRemote';
import { AtHomeOnlyNote } from '@/components/AtHomeOnly';
import { Hint, SectionCard } from '@/components/SectionCard';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useConfirm } from '@/hooks/useConfirm';
import { AwayOffHint, PeerStatusChip, PeerStatusHint } from './away/PeerStatus';
import { QrDialog } from './away/QrDialog';

import { PeerTable } from './PeerTable';

/** The device page's "Protect away from home" card (internal #214). Turn on puts
 *  the OptiGate app on the phone (Phase 2, internal #493); the VPN app's QR code
 *  stays for a device that can't run the app, out of the way. A phone the
 *  app manages has its own page instead (ManagedPhoneCards). */
export function AwayCard({
  deviceId,
  name,
  away,
  onEnrol,
}: {
  deviceId: number;
  name: string;
  away: DeviceAway;
  /** Put the OptiGate app on this phone. */
  onEnrol: () => void;
}) {
  const { t } = useTranslation('away');
  const confirm = useConfirm();
  const [issued, setIssued] = useState<IssuedConfig | null>(null);
  const show = (result: IssuedConfig) => {
    setIssued(result);
  };
  const turnOn = useActionMutation({
    mutationFn: awayApi.turnOn,
    invalidate: AWAY_INVALIDATE,
    onSuccess: show,
  });
  const newQr = useActionMutation({
    mutationFn: awayApi.newQr,
    invalidate: AWAY_INVALIDATE,
    onSuccess: show,
  });
  const turnOff = useActionMutation({ mutationFn: awayApi.turnOff, invalidate: AWAY_INVALIDATE });
  const busy = turnOn.isPending || newQr.isPending || turnOff.isPending;
  // Each shows a private key or a token: only from the home network (internal #247).
  const remote = useRemote();
  const peer = away.peer;

  const askNewQr = async () => {
    const ok = await confirm({
      title: t('card.new_qr_confirm.title'),
      body: t('card.new_qr_confirm.body'),
      points: [t('card.new_qr_confirm.point_1'), t('card.new_qr_confirm.point_2')],
      confirmLabel: t('card.new_qr_confirm.confirm'),
    });
    if (ok) newQr.mutate(deviceId);
  };
  const askTurnOff = async () => {
    const ok = await confirm({
      title: t('card.off_confirm.title'),
      body: t('card.off_confirm.body'),
      points: [t('card.off_confirm.point_1'), t('card.off_confirm.point_2')],
      confirmLabel: t('card.off_confirm.confirm'),
    });
    if (ok) turnOff.mutate(deviceId);
  };
  const manageButton = (label: string) => (
    <Button
      variant="contained"
      disabled={busy || remote}
      onClick={() => {
        onEnrol();
      }}
    >
      {label}
    </Button>
  );

  return (
    <SectionCard
      title={t('card.title')}
      actions={peer && <PeerStatusChip status={peer.status} on={away.enabled} />}
    >
      <Hint>{t('card.what')}</Hint>
      {away.enabled && <AtHomeOnlyNote />}
      {peer ? (
        <>
          <PeerStatusHint status={peer.status} on={away.enabled} />
          <PeerTable peer={peer} />
          <Stack direction="row" spacing={1} sx={{ flexWrap: 'wrap' }}>
            {away.enabled && manageButton(t('managed.manage'))}
            <Button disabled={busy || !away.enabled || remote} onClick={() => void askNewQr()}>
              {t('card.new_qr')}
            </Button>
            <Button color="error" disabled={busy} onClick={() => void askTurnOff()}>
              {t('card.turn_off')}
            </Button>
          </Stack>
        </>
      ) : away.enabled ? (
        <Stack spacing={1} sx={{ alignItems: 'flex-start' }}>
          {manageButton(t('card.turn_on'))}
          <Hint>{t('card.vpn_only_hint')}</Hint>
          <Button
            size="small"
            disabled={busy || remote}
            onClick={() => {
              turnOn.mutate(deviceId);
            }}
          >
            {t('card.vpn_only')}
          </Button>
        </Stack>
      ) : (
        <AwayOffHint />
      )}
      {issued && (
        <QrDialog
          name={name}
          issued={issued}
          onClose={() => {
            setIssued(null);
          }}
        />
      )}
    </SectionCard>
  );
}
