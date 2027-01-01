import Box from '@mui/material/Box';
import Stack from '@mui/material/Stack';
import type { ReactNode } from 'react';
import { useTranslation } from 'react-i18next';

import { ListRows } from '@/components/rows/ListRow';
import { ChangeRow } from '@/components/rows/ChangeRow';

/** One approved thing: how it is, and behind Change its own settings, then
 *  the buttons that take it away. */
export function ApprovedRow({
  title,
  link,
  state,
  tick,
  actions,
  children,
}: {
  title: string;
  /** Its name, opening it on the service's own site. */
  link: ReactNode;
  state: ReactNode;
  tick?: ReactNode;
  actions: ReactNode;
  /** Its settings' rows. */
  children: ReactNode;
}) {
  const { t } = useTranslation('integrations');
  return (
    <ChangeRow
      title={title}
      heading={
        <Stack direction="row" sx={{ alignItems: 'center', gap: 0.5 }}>
          {tick}
          <span>{link}</span>
        </Stack>
      }
      state={state}
    >
      <Box sx={{ borderLeft: 2, borderColor: 'divider', pl: 2 }}>
        <ListRows label={t('page.settings', { title })}>{children}</ListRows>
        <Stack direction="row" useFlexGap sx={{ flexWrap: 'wrap', gap: 1, mt: 1 }}>
          {actions}
        </Stack>
      </Box>
    </ChangeRow>
  );
}
