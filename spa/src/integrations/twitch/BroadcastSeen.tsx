import Alert from '@mui/material/Alert';

import { Hint } from '@/components/SectionCard';

import type { TwitchBroadcast, TwitchLabel } from './api';
import { labelNames } from './labels';
import { useTwitchText } from './text';

/** What OptiGate saw in a broadcast's stream while it was live, as the
 *  past-broadcast lists show it. */
export function BroadcastSeen({
  broadcast,
  labels,
}: {
  broadcast: TwitchBroadcast;
  labels: TwitchLabel[];
}) {
  const t = useTwitchText();
  const blocked = broadcast.categories.filter((category) => category.blocked);
  const seen = broadcast.categories.filter((category) => !category.blocked);
  return (
    <>
      {blocked.map((category) => (
        <Alert key={category.id} severity="warning" icon={false} sx={{ py: 0 }}>
          {t('broadcasts.blocked_category', { name: category.name })}
        </Alert>
      ))}
      {!broadcast.category_known && <Hint component="div">{t('broadcasts.category_unknown')}</Hint>}
      {seen.length > 0 && (
        <Hint component="div">
          {t('broadcasts.categories', { categories: seen.map(({ name }) => name).join(', ') })}
        </Hint>
      )}
      {broadcast.labels.length > 0 && (
        <Hint component="div">
          {/* Twitch's names, not its label ids (internal #463). */}
          {t('broadcasts.labels', { labels: labelNames(broadcast.labels, labels) })}
        </Hint>
      )}
    </>
  );
}
