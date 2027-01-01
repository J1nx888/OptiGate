import Box from '@mui/material/Box';
import Stack from '@mui/material/Stack';
import Typography from '@mui/material/Typography';
import { useTranslation } from 'react-i18next';

import type { SafetyFindingRecord, SearchLine } from '@/api/endpoints/awayFromHome';
import { formatTimestamp } from '@/datetime/format';
import { useHouseholdZone } from '@/datetime/useHouseholdZone';

/** A flagged search (internal #535): the searches before it, the search itself marked, and the searches after it. */
export function AlertSearches({
  record,
  device,
}: {
  record: SafetyFindingRecord;
  /** The phone's label. */
  device: string;
}) {
  const { t } = useTranslation('away');
  const flagged: SearchLine = {
    browser: record.browser ?? 'chrome',
    text: record.text ?? '',
    sent_ms: record.sent_ms ?? 0,
  };
  // A search's record carries the searches made around it.
  const before = (record.before ?? []) as SearchLine[];
  const after = record.after as SearchLine[] | undefined;

  return (
    <Stack spacing={1}>
      <Typography variant="body2">{t('safety.alerts.searches.intro', { name: device })}</Typography>
      {before.map((line, index) => (
        <Searched key={`before-${String(index)}-${String(line.sent_ms)}`} line={line} />
      ))}
      <Searched line={flagged} flagged />
      {(after ?? []).map((line, index) => (
        <Searched key={`after-${String(index)}-${String(line.sent_ms)}`} line={line} />
      ))}
      {after === undefined && (
        <Typography variant="body2" color="text.secondary">
          {t('safety.alerts.searches.waiting_after')}
        </Typography>
      )}
    </Stack>
  );
}

function Searched({ line, flagged = false }: { line: SearchLine; flagged?: boolean }) {
  const { t } = useTranslation('away');
  const zone = useHouseholdZone();

  return (
    <Box
      sx={{
        p: 1,
        borderRadius: 1,
        border: 2,
        borderColor: flagged ? 'warning.main' : 'transparent',
        bgcolor: 'action.hover',
      }}
    >
      <Typography variant="caption" color="text.secondary">
        {t('safety.alerts.searches.who', {
          browser: t(`safety.alerts.browser.${line.browser}`, { defaultValue: line.browser }),
          when: formatTimestamp(new Date(line.sent_ms).toISOString(), zone),
        })}
        {flagged && ` · ${t('safety.alerts.searches.flagged')}`}
      </Typography>
      <Typography variant="body2" sx={{ overflowWrap: 'anywhere', whiteSpace: 'pre-wrap' }}>
        {line.text}
      </Typography>
    </Box>
  );
}
