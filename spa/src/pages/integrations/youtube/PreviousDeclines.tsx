import Alert from '@mui/material/Alert';
import Box from '@mui/material/Box';
import { useTranslation } from 'react-i18next';

import type { YouTubePreviousDecline, YouTubeRequest } from '@/api/endpoints/youtube';
import { Timestamp } from '@/components/Timestamp';

type Subject = 'item' | 'channel';

/** Under a waiting request: it, or its channel, was declined in the last
 *  month (internal #170). For the parent to know; nothing is refused by it. */
export function PreviousDeclines({ previous }: { previous: YouTubeRequest['previous'] }) {
  const { t } = useTranslation('integrations');

  if (!previous) return null;

  const lines: { subject: Subject; decline: YouTubePreviousDecline }[] = [
    ...previous.item.map((decline) => ({ subject: 'item' as const, decline })),
    ...previous.channel.map((decline) => ({ subject: 'channel' as const, decline })),
  ];
  const total = lines.reduce((sum, line) => sum + line.decline.count, 0);

  return (
    <Alert severity="warning" icon={false} sx={{ mt: 1, py: 0 }}>
      <strong>{t('youtube.requests.previous.title', { count: total })}</strong>
      <Box component="ul" sx={{ m: 0, pl: 2.5 }}>
        {lines.map(({ subject, decline }) => (
          <li key={`${subject}-${decline.name}`}>
            {t(
              `youtube.requests.previous.${subject}_${decline.same_requester ? 'same' : 'other'}`,
              { name: decline.name, count: decline.count },
            )}{' '}
            <Timestamp value={decline.last_declined_at} />
            {decline.automatic && <> {t('youtube.requests.previous.automatic')}</>}
            {decline.note && <> {t('youtube.requests.previous.note', { note: decline.note })}</>}
          </li>
        ))}
      </Box>
    </Alert>
  );
}
