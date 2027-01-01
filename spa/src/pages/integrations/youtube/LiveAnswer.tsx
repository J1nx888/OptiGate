import Chip from '@mui/material/Chip';
import FormControlLabel from '@mui/material/FormControlLabel';
import MenuItem from '@mui/material/MenuItem';
import Radio from '@mui/material/Radio';
import RadioGroup from '@mui/material/RadioGroup';
import TextField from '@mui/material/TextField';
import { useTranslation } from 'react-i18next';

import type { YouTubeRequest } from '@/api/endpoints/youtube';
import { Timestamp } from '@/components/Timestamp';

import { type LiveChoice, WHAT, WHO } from './liveRequests';

/** "Live now" or "Upcoming, Sat 3:00 PM", or "All live streams". */
export function LiveBadge({ request }: { request: YouTubeRequest }) {
  const { t } = useTranslation('integrations');
  if (request.kind === 'live') {
    return <Chip size="small" color="error" label={t('youtube.requests.live.all')} />;
  }
  if (request.live_state === 'live') {
    return <Chip size="small" color="error" label={t('youtube.requests.live.now')} />;
  }
  return (
    <Chip
      size="small"
      color="warning"
      label={
        <>
          {t('youtube.requests.live.upcoming')} <Timestamp value={request.live_starts_at} />
        </>
      }
    />
  );
}

export function LiveAnswer({
  request,
  value,
  onChange,
}: {
  request: YouTubeRequest;
  value: LiveChoice;
  onChange: (choice: LiveChoice) => void;
}) {
  const { t } = useTranslation('integrations');
  const name = request.requester.name;
  const whoSelect = (
    <TextField
      select
      size="small"
      label={t('youtube.requests.live.for')}
      value={value.who}
      disabled={value.what !== WHAT.channel}
      onChange={(e) => {
        onChange({ ...value, who: e.target.value as LiveChoice['who'] });
      }}
      sx={{ minWidth: 220, mt: 1 }}
    >
      <MenuItem value={WHO.asker}>{name}</MenuItem>
      <MenuItem value={WHO.everyone}>{t('youtube.requests.live.everyone')}</MenuItem>
    </TextField>
  );

  return (
    <div>
      <RadioGroup
        value={value.what}
        onChange={(e) => {
          onChange({ ...value, what: e.target.value as LiveChoice['what'] });
        }}
        aria-label={t('youtube.requests.live.choice', { title: request.title })}
      >
        {request.kind !== 'live' && (
          <FormControlLabel
            value={WHAT.stream}
            control={<Radio size="small" />}
            label={t('youtube.requests.live.stream', { name })}
          />
        )}
        <FormControlLabel
          value={WHAT.channel}
          control={<Radio size="small" />}
          label={t('youtube.requests.live.channel', {
            channel: request.channel_title ?? request.title,
          })}
        />
      </RadioGroup>
      {whoSelect}
    </div>
  );
}
