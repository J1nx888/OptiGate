import Button from '@mui/material/Button';
import Stack from '@mui/material/Stack';
import Typography from '@mui/material/Typography';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';

import type { AppDecision, ManagedAppItem } from '@/api/endpoints/awayFromHome';
import { Hint } from '@/components/SectionCard';
import { STICKY_BOTTOM } from '@/components/scrollClearance';

import { useConfirmTurnDown } from './useConfirmTurnDown';
import { WaitingGroup } from './WaitingGroup';

type Send = (decisions: { package: string; decision: AppDecision }[]) => void;

/** The apps waiting for a parent (internal #214 slice 3): tick apps, then
 *  approve or turn down the ticked ones, so a decision can't land on the
 *  row above or below. Apps that came with the phone are grouped apart
 *  from ones installed later. */
export function WaitingApps({
  pending,
  person,
  busy,
  send,
}: {
  pending: ManagedAppItem[];
  person: string;
  busy: boolean;
  send: Send;
}) {
  const { t } = useTranslation('away');
  const confirmTurnDown = useConfirmTurnDown();
  const [picked, setPicked] = useState<Set<string>>(new Set());

  // A decided app leaves the list, and its tick with it.
  const ticked = new Set(pending.map((app) => app.package).filter((pkg) => picked.has(pkg)));
  const chosen = pending.filter((app) => ticked.has(app.package));
  const preloaded = pending.filter((app) => app.preloaded);
  const installed = pending.filter((app) => !app.preloaded);

  const tick = (packages: string[], on: boolean) => {
    const next = new Set(ticked);
    packages.forEach((pkg) => (on ? next.add(pkg) : next.delete(pkg)));
    setPicked(next);
  };
  const decide = (decision: AppDecision) => {
    send(chosen.map((app) => ({ package: app.package, decision })));
  };
  const askTurnDown = async () => {
    if (await confirmTurnDown(chosen, person)) decide('not_approved');
  };

  return (
    <Stack spacing={1}>
      <Typography variant="subtitle2" component="h4">
        {t('apps.waiting', { count: pending.length })}
      </Typography>
      {pending.some((app) => app.review) && <Hint>{t('apps.review')}</Hint>}
      {installed.length > 0 && (
        <WaitingGroup
          title={t('apps.group_installed', { count: installed.length })}
          label={t('apps.waiting_aria_installed')}
          apps={installed}
          idOf={(app) => app.package}
          ticked={ticked}
          onTick={tick}
        />
      )}
      {preloaded.length > 0 && (
        <WaitingGroup
          title={t('apps.group_preloaded', { count: preloaded.length })}
          label={t('apps.waiting_aria_preloaded')}
          apps={preloaded}
          idOf={(app) => app.package}
          ticked={ticked}
          onTick={tick}
        />
      )}
      {/* Stays on screen while scrolling a long list, next to what was ticked. */}
      <Stack
        spacing={1}
        sx={{
          position: 'sticky',
          bottom: STICKY_BOTTOM,
          zIndex: 1,
          py: 1,
          bgcolor: 'background.paper',
          borderTop: 1,
          borderColor: 'divider',
        }}
      >
        <Hint>
          {chosen.length === 0
            ? t('apps.none_ticked')
            : t('apps.ticked', { apps: chosen.map((app) => app.label).join(', ') })}
        </Hint>
        <Stack direction="row" spacing={1} sx={{ flexWrap: 'wrap' }}>
          <Button
            variant="contained"
            disabled={busy || chosen.length === 0}
            onClick={() => {
              decide('approved');
            }}
          >
            {t('apps.approve_ticked', { count: chosen.length })}
          </Button>
          <Button
            color="error"
            disabled={busy || chosen.length === 0}
            onClick={() => void askTurnDown()}
          >
            {t('apps.down_ticked', { count: chosen.length })}
          </Button>
        </Stack>
      </Stack>
    </Stack>
  );
}
