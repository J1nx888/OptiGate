import Alert from '@mui/material/Alert';
import Box from '@mui/material/Box';

import type { PreviousDecline, PreviousDeclines as Previous } from '@/api/endpoints/curated';
import { Timestamp } from '@/components/Timestamp';

import type { CuratedText } from './text';

type Subject = 'item' | 'channel';

function lineKey(subject: Subject, decline: PreviousDecline) {
  return `requests.previous.${subject}_${decline.same_requester ? 'same' : 'other'}` as const;
}

/** Under a waiting request: it, or what it belongs to, was declined in
 *  the last month (internal #170). For the parent to know; nothing is refused
 *  by it. */
export function PreviousDeclines({
  text,
  previous,
}: {
  text: CuratedText;
  previous: Previous | null | undefined;
}) {
  if (!previous) return null;

  const lines: { subject: Subject; decline: PreviousDecline }[] = [
    ...previous.item.map((decline) => ({ subject: 'item' as const, decline })),
    ...previous.channel.map((decline) => ({ subject: 'channel' as const, decline })),
  ];
  const total = lines.reduce((sum, line) => sum + line.decline.count, 0);

  return (
    <Alert severity="warning" icon={false} sx={{ mt: 1, py: 0 }}>
      <strong>{text('requests.previous.title', { count: total })}</strong>
      <Box component="ul" sx={{ m: 0, pl: 2.5 }}>
        {lines.map(({ subject, decline }) => (
          <li key={`${subject}-${decline.name}`}>
            {text(lineKey(subject, decline), { name: decline.name, count: decline.count })}{' '}
            <Timestamp value={decline.last_declined_at} />
            {decline.automatic && <> {text('requests.previous.automatic')}</>}
            {decline.note && <> {text('requests.previous.note', { note: decline.note })}</>}
          </li>
        ))}
      </Box>
    </Alert>
  );
}
