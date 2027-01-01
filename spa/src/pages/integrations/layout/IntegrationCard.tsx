import Box from '@mui/material/Box';
import Card from '@mui/material/Card';
import CardContent from '@mui/material/CardContent';
import Collapse from '@mui/material/Collapse';
import Stack from '@mui/material/Stack';
import { type ReactNode, useState } from 'react';
import { useTranslation } from 'react-i18next';

import { AddToggle } from '@/components/AddToggle';
import { sentences } from '@/pages/devices/sentences';

import { IntegrationTitle } from './IntegrationTitle';
import type { PageText } from './text';

/** The top of an integration's page: its name, how it is now, and the form
 *  that adds to it, opened by its button. */
export function IntegrationCard({
  text,
  enabled,
  addForm,
}: {
  text: PageText;
  enabled: boolean;
  addForm: (close: () => void) => ReactNode;
}) {
  const { t } = useTranslation('integrations');
  const [adding, setAdding] = useState(false);
  return (
    <Card sx={{ mb: 2 }}>
      <CardContent sx={{ '&:last-child': { pb: 2 } }}>
        <Stack
          direction="row"
          useFlexGap
          sx={{ flexWrap: 'wrap', gap: 1, alignItems: 'center', justifyContent: 'space-between' }}
        >
          <IntegrationTitle
            name={text('title')}
            state={enabled ? sentences([t('page.on'), text('page.summary')]) : text('page.off')}
          />
          <AddToggle label={text('page.add')} adding={adding} onChange={setAdding} />
        </Stack>
        <Collapse in={adding} unmountOnExit>
          <Box sx={{ pt: 2 }}>
            {addForm(() => {
              setAdding(false);
            })}
          </Box>
        </Collapse>
      </CardContent>
    </Card>
  );
}
