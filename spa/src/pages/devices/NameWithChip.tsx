import Stack from '@mui/material/Stack';
import type { ReactNode } from 'react';
import { useTranslation } from 'react-i18next';

import { StatusChip, type StatusTone } from '@/components/badges';

import type { DeviceException } from './status';

const TONE: Record<DeviceException, StatusTone> = {
  not_filtered: 'pending',
  paused: 'blocked',
  paused_with_child: 'blocked',
  paused_with_house: 'blocked',
  waiting: 'pending',
};

/** A device's or group's name, with a chip only when something about it is
 *  out of the ordinary; one that lost its owner says so as well. */
export function NameWithChip({
  exception,
  needsOwner = false,
  children,
}: {
  exception: DeviceException | null;
  needsOwner?: boolean;
  children: ReactNode;
}) {
  const { t } = useTranslation('devices');
  return (
    <Stack direction="row" useFlexGap sx={{ gap: 1, alignItems: 'center', flexWrap: 'wrap' }}>
      {children}
      {exception && <StatusChip tone={TONE[exception]} label={t(`exception.${exception}`)} />}
      {needsOwner && <StatusChip tone="pending" label={t('needs_owner.chip')} />}
    </Stack>
  );
}
