import Button from '@mui/material/Button';

import { Hint, SectionCard } from '@/components/SectionCard';
import { Timestamp } from '@/components/Timestamp';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useConfirm } from '@/hooks/useConfirm';
import { sentences } from '@/pages/devices/sentences';
import { ListRow, ListRows } from '@/components/rows/ListRow';

import { twitchApi, twitchKeys, type TwitchException, type TwitchLabel } from './api';
import { labelNames } from './labels';
import { useTwitchText } from './text';

/** Streams a parent allowed once from a request, while they are on. Each
 *  can be withdrawn; giving and withdrawing are on the Events page. */
export function AllowedStreams({
  streams,
  labels,
}: {
  streams: TwitchException[];
  labels: TwitchLabel[];
}) {
  const t = useTwitchText();
  if (streams.length === 0) return null;
  return (
    <SectionCard title={t('exceptions.title', { count: streams.length })}>
      <Hint>{t('exceptions.hint')}</Hint>
      <ListRows label={t('exceptions.aria')}>
        {streams.map((stream) => (
          <AllowedStream key={stream.id} stream={stream} labels={labels} />
        ))}
      </ListRows>
    </SectionCard>
  );
}

function AllowedStream({ stream, labels }: { stream: TwitchException; labels: TwitchLabel[] }) {
  const t = useTwitchText();
  const confirm = useConfirm();
  const withdraw = useActionMutation({
    mutationFn: twitchApi.withdrawException,
    invalidate: [twitchKeys.view],
  });
  const title = stream.channel_title ?? stream.channel_id;
  const askWithdraw = async () => {
    const agreed = await confirm({
      body: t('exceptions.confirm_withdraw', { title, name: stream.who }),
      confirmLabel: t('exceptions.withdraw'),
      destructive: true,
    });
    if (agreed) withdraw.mutate(stream.id);
  };
  return (
    <ListRow
      hint={
        <>
          {sentences([
            stream.stream_title,
            t('exceptions.for', { name: stream.who }),
            stream.labels.length > 0 &&
              t('exceptions.labels', { labels: labelNames(stream.labels, labels) }),
            stream.category_id !== null &&
              t('exceptions.category', { name: stream.category_name ?? stream.category_id }),
          ])}{' '}
          {t('exceptions.when')} <Timestamp value={stream.created_at} />
        </>
      }
      actions={
        <Button
          size="small"
          color="error"
          disabled={withdraw.isPending}
          aria-label={t('exceptions.withdraw_named', { title })}
          onClick={() => void askWithdraw()}
        >
          {t('exceptions.withdraw')}
        </Button>
      }
    >
      {title}
    </ListRow>
  );
}
