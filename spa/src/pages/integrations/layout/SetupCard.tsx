import Box from '@mui/material/Box';
import Button from '@mui/material/Button';
import type { ReactNode } from 'react';
import { useTranslation } from 'react-i18next';

import { SectionCard } from '@/components/SectionCard';
import { sentences } from '@/pages/devices/sentences';
import { ListRow, ListRows } from '@/components/rows/ListRow';
import { ChangeRow } from '@/components/rows/ChangeRow';

import type { PageText } from './text';

/** How the integration is set up, a row per setting; the last turns the
 *  whole integration on or off. */
export function SetupCard({
  text,
  enabled,
  missing,
  effects,
  approved,
  busy,
  onSwitch,
  children,
}: {
  text: PageText;
  enabled: boolean;
  /** What it needs before it can be turned on, while it lacks that. */
  missing?: string;
  /** What it does and doesn't change, one line each. */
  effects: ReactNode[];
  /** How many approvals it has. */
  approved: number;
  busy: boolean;
  /** Asks first, then turns it on or off. */
  onSwitch: () => void;
  /** Its own settings' rows. */
  children: ReactNode;
}) {
  const { t } = useTranslation('integrations');
  const lines = (
    <Box component="ul" sx={{ m: 0, pl: 3, '& li': { mb: 0.5 } }}>
      {effects.map((effect, index) => (
        <li key={index}>{effect}</li>
      ))}
    </Box>
  );
  return (
    <SectionCard title={t('page.setup')}>
      {!enabled && lines}
      <ListRows label={t('page.setup')}>
        {enabled && (
          <ChangeRow title={t('page.what_it_does')} action={t('page.read')}>
            {lines}
          </ChangeRow>
        )}
        {children}
        <ListRow
          hint={
            enabled
              ? t('page.kept_when_off')
              : sentences([
                  missing ?? t('page.then_choose'),
                  approved > 0 && t('page.kept', { count: approved }),
                ])
          }
          actions={
            <Button
              size="small"
              variant={enabled ? 'outlined' : 'contained'}
              color={enabled ? 'error' : 'primary'}
              disabled={busy || (!enabled && missing !== undefined)}
              aria-label={text(enabled ? 'page.turn_off' : 'page.turn_on')}
              onClick={onSwitch}
            >
              {t(enabled ? 'page.turn_off' : 'page.turn_on')}
            </Button>
          }
        >
          {text(enabled ? 'page.turn_off' : 'page.turn_on')}
        </ListRow>
      </ListRows>
    </SectionCard>
  );
}
