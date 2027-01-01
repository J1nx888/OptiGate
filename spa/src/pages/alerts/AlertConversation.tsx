import Box from '@mui/material/Box';
import Stack from '@mui/material/Stack';
import Typography from '@mui/material/Typography';
import { useTranslation } from 'react-i18next';

import type { MessageLine, SafetyFindingRecord } from '@/api/endpoints/awayFromHome';
import { formatTimestamp } from '@/datetime/format';
import { useHouseholdZone } from '@/datetime/useHouseholdZone';

/**
 * A flagged text message (internal #535): the texts before it, the text itself marked, and the texts after it. A
 * conversation the box judged has only its last texts, the one that sent it to the box marked.
 */
export function AlertConversation({ record, name }: { record: SafetyFindingRecord; name: string }) {
  const { t } = useTranslation('away');
  const party = record.party ?? t('safety.alerts.conversation.someone');
  const flagged: MessageLine = {
    direction: record.direction ?? 'in',
    text: record.text ?? '',
    sent_ms: record.sent_ms ?? 0,
  };
  // A message's record carries texts of its conversation.
  const before = (record.before ?? []) as MessageLine[];
  const after = record.after as MessageLine[] | undefined;
  const judged = record.flagged_by === 'conversation';

  return (
    <Stack spacing={1}>
      <Typography variant="body2">
        {t(
          judged ? 'safety.alerts.conversation.intro_judged' : 'safety.alerts.conversation.intro',
          { name, party },
        )}
      </Typography>
      {before.map((line, index) => (
        <Text
          key={`before-${String(index)}-${String(line.sent_ms)}`}
          line={line}
          name={name}
          party={party}
        />
      ))}
      <Text line={flagged} name={name} party={party} flagged />
      {(after ?? []).map((line, index) => (
        <Text
          key={`after-${String(index)}-${String(line.sent_ms)}`}
          line={line}
          name={name}
          party={party}
        />
      ))}
      {after === undefined && (
        <Typography variant="body2" color="text.secondary">
          {t('safety.alerts.conversation.waiting_after')}
        </Typography>
      )}
    </Stack>
  );
}

function Text({
  line,
  name,
  party,
  flagged = false,
}: {
  line: MessageLine;
  name: string;
  party: string;
  flagged?: boolean;
}) {
  const { t } = useTranslation('away');
  const zone = useHouseholdZone();
  const who = line.direction === 'out' ? name : party;

  return (
    <Box
      sx={{
        p: 1,
        borderRadius: 1,
        border: 2,
        borderColor: flagged ? 'warning.main' : 'transparent',
        bgcolor: 'action.hover',
        alignSelf: line.direction === 'out' ? 'flex-end' : 'flex-start',
        maxWidth: '85%',
      }}
    >
      <Typography variant="caption" color="text.secondary">
        {t('safety.alerts.conversation.who', {
          who,
          when: formatTimestamp(new Date(line.sent_ms).toISOString(), zone),
        })}
        {flagged && ` · ${t('safety.alerts.conversation.flagged')}`}
      </Typography>
      <Typography variant="body2" sx={{ overflowWrap: 'anywhere', whiteSpace: 'pre-wrap' }}>
        {line.text}
      </Typography>
    </Box>
  );
}
