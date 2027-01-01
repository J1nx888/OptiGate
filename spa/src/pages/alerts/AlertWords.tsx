import Box from '@mui/material/Box';
import Typography from '@mui/material/Typography';
import { useTranslation } from 'react-i18next';

import type { SafetyFindingRecord } from '@/api/endpoints/awayFromHome';

/** The words the phone read in a picture (internal #534 step 3), the lines that
 *  were flagged marked. */
export function AlertWords({ record }: { record: SafetyFindingRecord }) {
  const { t } = useTranslation('away');
  const flagged = new Set(record.flagged_lines);

  if (!record.words) return null;

  return (
    <Box>
      <Typography variant="subtitle2" component="h4">
        {t('safety.alerts.words.title')}
      </Typography>
      <Typography
        variant="body2"
        component="div"
        sx={{ whiteSpace: 'pre-wrap', overflowWrap: 'anywhere' }}
      >
        {record.words.split('\n').map((line, index) => (
          <div key={index}>{flagged.has(line) ? <mark>{line}</mark> : line}</div>
        ))}
      </Typography>
      <Typography variant="body2" color="text.secondary">
        {t('safety.alerts.words.hint')}
      </Typography>
    </Box>
  );
}
