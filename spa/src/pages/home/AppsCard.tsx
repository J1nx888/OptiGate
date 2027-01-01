import Box from '@mui/material/Box';
import Button from '@mui/material/Button';
import Stack from '@mui/material/Stack';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';

import { type AppDecision, AWAY_INVALIDATE, awayApi } from '@/api/endpoints/awayFromHome';
import type { WaitingApp } from '@/api/endpoints/home';
import { Hint, SectionCard } from '@/components/SectionCard';
import { STICKY_BOTTOM } from '@/components/scrollClearance';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useConfirmTurnDown } from '@/pages/devices/useConfirmTurnDown';
import { WaitingGroup } from '@/pages/devices/WaitingGroup';

/** How many of one child's apps show before "Show all": a phone just set up
 *  can have dozens. */
const SHORT_LIST = 6;

const idOf = (app: WaitingApp) => `${String(app.user_id)}:${app.package}`;

const groupBy = (apps: WaitingApp[], keyOf: (app: WaitingApp) => number) => {
  const groups = new Map<number, WaitingApp[]>();
  for (const app of apps) groups.set(keyOf(app), [...(groups.get(keyOf(app)) ?? []), app]);
  return [...groups.values()];
};

/** Every child's apps that wait for a parent: tick them, whoever's they
 *  are, then approve or turn down the ticked ones together. */
export function AppsCard({ apps }: { apps: WaitingApp[] }) {
  const { t, i18n } = useTranslation(['home', 'away']);
  const confirmTurnDown = useConfirmTurnDown();
  const decide = useActionMutation({ mutationFn: awayApi.decideApps, invalidate: AWAY_INVALIDATE });
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const [opened, setOpened] = useState<Set<number>>(new Set());
  if (apps.length === 0) return null;

  // A decided app leaves the list, and its tick with it.
  const chosen = apps.filter((app) => picked.has(idOf(app)));
  const ticked = new Set(chosen.map(idOf));

  const tick = (ids: string[], on: boolean) => {
    const next = new Set(ticked);
    ids.forEach((id) => (on ? next.add(id) : next.delete(id)));
    setPicked(next);
  };
  const send = (decision: AppDecision) => {
    for (const batch of groupBy(chosen, (app) => app.device_id)) {
      const [first] = batch;
      if (!first) continue;
      decide.mutate({
        deviceId: first.device_id,
        decisions: batch.map((app) => ({ package: app.package, decision })),
      });
    }
  };
  const askTurnDown = async () => {
    const names = [...new Set(chosen.map((app) => app.person))];
    const who = new Intl.ListFormat(i18n.language, { type: 'conjunction' }).format(names);
    if (await confirmTurnDown(chosen, who)) send('not_approved');
  };

  return (
    <SectionCard title={t('apps.title', { count: apps.length })} highlight>
      {groupBy(apps, (app) => app.user_id).map((all) => {
        const [first] = all;
        if (!first) return null;
        const { user_id: userId, person } = first;
        const whole = opened.has(userId) || all.length <= SHORT_LIST;
        return (
          <Box key={userId}>
            <WaitingGroup
              title={t('apps.of', { name: person, count: all.length })}
              label={t('apps.of_aria', { name: person })}
              apps={whole ? all : all.slice(0, SHORT_LIST)}
              idOf={idOf}
              ticked={ticked}
              onTick={tick}
            />
            {!whole && (
              <Button
                size="small"
                onClick={() => {
                  setOpened(new Set([...opened, userId]));
                }}
              >
                {t('apps.show_all', { name: person, count: all.length })}
              </Button>
            )}
          </Box>
        );
      })}
      {/* With something ticked it stays on screen while scrolling the list. */}
      <Stack
        spacing={1}
        sx={{
          position: chosen.length > 0 ? 'sticky' : 'static',
          bottom: STICKY_BOTTOM,
          zIndex: 1,
          py: 1,
          bgcolor: 'background.paper',
        }}
      >
        {chosen.length > 0 && (
          <Hint>
            {t('away:apps.ticked', {
              apps: chosen.map((app) => app.label).join(', '),
            })}
          </Hint>
        )}
        <Stack direction="row" spacing={1}>
          <Button
            variant="contained"
            disabled={decide.isPending || chosen.length === 0}
            onClick={() => {
              send('approved');
            }}
          >
            {t('apps.approve')}
          </Button>
          <Button
            color="error"
            disabled={decide.isPending || chosen.length === 0}
            onClick={() => void askTurnDown()}
          >
            {t('apps.turn_down')}
          </Button>
        </Stack>
      </Stack>
    </SectionCard>
  );
}
