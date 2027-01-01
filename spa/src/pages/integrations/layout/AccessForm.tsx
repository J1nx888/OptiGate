import Box from '@mui/material/Box';
import Button from '@mui/material/Button';
import Stack from '@mui/material/Stack';
import { useTranslation } from 'react-i18next';

import type { AccessSelection } from '@/api/types';
import { AccessSelector } from '@/components/AccessSelector';
import { Hint } from '@/components/SectionCard';
import { useStateWhile } from '@/hooks/useStateWhile';

/** Changes who an approved thing is for. */
export function AccessForm({
  access,
  hint,
  busy,
  onSave,
}: {
  access: AccessSelection;
  hint?: string;
  busy: boolean;
  onSave: (access: AccessSelection) => void;
}) {
  const { t } = useTranslation('integrations');
  const [chosen, setChosen] = useStateWhile(JSON.stringify(access), access);
  return (
    <Stack spacing={1.5}>
      {hint && <Hint>{hint}</Hint>}
      <AccessSelector variant="allow" value={chosen} onChange={setChosen} />
      <Box>
        <Button
          variant="contained"
          size="small"
          disabled={busy}
          onClick={() => {
            onSave(chosen);
          }}
        >
          {t('page.save')}
        </Button>
      </Box>
    </Stack>
  );
}
