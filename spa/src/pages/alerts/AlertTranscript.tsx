import Alert from '@mui/material/Alert';
import Box from '@mui/material/Box';
import Button from '@mui/material/Button';
import Stack from '@mui/material/Stack';
import TextField from '@mui/material/TextField';
import Typography from '@mui/material/Typography';
import { useQuery } from '@tanstack/react-query';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';

import {
  awayApi,
  awayKeys,
  type SafetyTranscriptState,
  type TranscriptLine,
} from '@/api/endpoints/awayFromHome';
import { formatPlayTime } from '@/datetime/format';

/** A flagged video's transcript (internal #534 step 4d, design note 7.4): asked
 *  for only when a parent chooses to read it, since the box writes the look
 *  to Events. Searchable; each line's time jumps the player there, and the
 *  lines the sound was flagged for are highlighted with what for. */
export function AlertTranscript({
  deviceId,
  alertId,
  state,
  onJump,
}: {
  deviceId: number;
  alertId: number;
  state: SafetyTranscriptState;
  onJump: (ms: number) => void;
}) {
  const { t } = useTranslation('away');
  const [reading, setReading] = useState(false);
  const [search, setSearch] = useState('');
  const transcript = useQuery({
    queryKey: awayKeys.safetyTranscript(deviceId, alertId),
    queryFn: () => awayApi.safetyTranscript({ deviceId, alertId }),
    enabled: reading,
    staleTime: Infinity,
  });

  if (state !== 'done') {
    return (
      <Typography variant="body2" color="text.secondary">
        {t(`safety.alerts.transcript.${state}`)}
      </Typography>
    );
  }
  if (!reading) {
    return (
      <Box>
        <Button
          variant="outlined"
          onClick={() => {
            setReading(true);
          }}
        >
          {t('safety.alerts.transcript.show')}
        </Button>
      </Box>
    );
  }
  if (transcript.isError) {
    return <Alert severity="error">{t('safety.alerts.transcript.unreadable')}</Alert>;
  }
  if (!transcript.data) {
    return <Typography variant="body2">{t('safety.alerts.transcript.loading')}</Typography>;
  }

  const wanted = search.trim().toLocaleLowerCase();
  const lines = transcript.data.segments.filter(
    (line) => !wanted || line.text.toLocaleLowerCase().includes(wanted),
  );

  return (
    <Stack spacing={1}>
      <Typography variant="subtitle2" component="h4">
        {t('safety.alerts.transcript.title')}
      </Typography>
      <TextField
        size="small"
        label={t('safety.alerts.transcript.search')}
        value={search}
        onChange={(event) => {
          setSearch(event.target.value);
        }}
      />
      {transcript.data.segments.length === 0 && (
        <Typography variant="body2">{t('safety.alerts.transcript.empty')}</Typography>
      )}
      <Box
        component="ol"
        sx={{ m: 0, p: 0, listStyle: 'none', maxHeight: '40vh', overflowY: 'auto' }}
      >
        {lines.map((line) => (
          <Line key={line.start_ms} line={line} onJump={onJump} />
        ))}
      </Box>
    </Stack>
  );
}

function Line({ line, onJump }: { line: TranscriptLine; onJump: (ms: number) => void }) {
  const { t } = useTranslation('away');
  const flagged = line.categories.length > 0;
  return (
    <Box component="li" sx={{ display: 'flex', gap: 1, alignItems: 'baseline', py: 0.25 }}>
      <Button
        size="small"
        variant="text"
        sx={{ minWidth: 0, flexShrink: 0 }}
        aria-label={t('safety.alerts.transcript.jump', { at: formatPlayTime(line.start_ms) })}
        onClick={() => {
          onJump(line.start_ms);
        }}
      >
        {formatPlayTime(line.start_ms)}
      </Button>
      <Typography variant="body2">
        {flagged ? <mark>{line.text}</mark> : line.text}
        {flagged && (
          <Typography component="span" variant="caption" color="error" sx={{ ml: 1 }}>
            {line.categories
              .map((category) =>
                t(`safety.alerts.category.${category}`, { defaultValue: category }),
              )
              .join(', ')}
          </Typography>
        )}
      </Typography>
    </Box>
  );
}
