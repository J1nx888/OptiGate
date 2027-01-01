import Alert from '@mui/material/Alert';
import Button from '@mui/material/Button';
import Checkbox from '@mui/material/Checkbox';
import Link from '@mui/material/Link';
import Stack from '@mui/material/Stack';
import { useState } from 'react';

import { Hint } from '@/components/SectionCard';
import { Timestamp } from '@/components/Timestamp';
import { useActionMutation } from '@/hooks/useActionMutation';
import { PreviousDeclines } from '@/pages/integrations/curated/PreviousDeclines';
import { RequestItem } from '@/pages/integrations/layout/RequestsCard';
import { formatDuration } from '@/watch/format';

import { twitchApi, twitchKeys, type TwitchLabel, type TwitchRequest } from './api';
import { BroadcastSeen } from './BroadcastSeen';
import { ChannelLink } from './ChannelLink';
import { useTwitchText } from './text';
import { blockedCategories, useConfirmBlockedCategories } from './useConfirmBlockedCategories';

/** Past broadcasts a child asked for together (internal #332 step 8): approving
 *  the ticked ones declines the rest. One Twitch no longer has can only be
 *  declined. */
export function BatchRequest({
  request,
  batch,
  labels,
}: {
  /** The first, which stands for them all. */
  request: TwitchRequest;
  batch: TwitchRequest[];
  labels: TwitchLabel[];
}) {
  const t = useTwitchText();
  const confirmBlocked = useConfirmBlockedCategories();
  const decide = useActionMutation({
    mutationFn: twitchApi.decideBatch,
    invalidate: [twitchKeys.view],
  });
  const [unticked, setUnticked] = useState<ReadonlySet<string>>(new Set());
  const batchId = request.batch_id ?? '';
  const ticked = batch.flatMap(({ target_id: id, broadcast }) =>
    broadcast && !unticked.has(id) ? broadcast : [],
  );

  const approve = async (note: string | undefined) => {
    if (!(await confirmBlocked(ticked))) return;
    decide.mutate({
      batchId,
      videoIds: ticked.map((broadcast) => broadcast.video_id),
      note,
      confirmBlocked: ticked.some((broadcast) => blockedCategories(broadcast).length > 0),
    });
  };
  const tick = (id: string, on: boolean) => {
    const next = new Set(unticked);
    if (on) next.delete(id);
    else next.add(id);
    setUnticked(next);
  };
  return (
    <RequestItem
      request={request}
      heading={
        <ChannelLink login={request.login}>
          {request.channel_title ?? request.channel_id ?? ''}
        </ChannelLink>
      }
      about={
        <>
          {t('requests.kind.batch', { count: batch.length })}. {t('requests.batch_hint')}
        </>
      }
      previous={
        <>
          <Stack
            component="ul"
            spacing={1}
            aria-label={t('requests.batch_aria')}
            sx={{ listStyle: 'none', p: 0, my: 1 }}
          >
            {batch.map((item) => (
              <BatchItem
                key={item.id}
                request={item}
                labels={labels}
                ticked={item.broadcast !== null && !unticked.has(item.target_id)}
                onTick={(on) => {
                  tick(item.target_id, on);
                }}
              />
            ))}
          </Stack>
          <PreviousDeclines text={t} previous={request.previous} />
        </>
      }
      answers={(note) => (
        <>
          <Button
            size="small"
            variant="contained"
            disabled={decide.isPending || ticked.length === 0}
            onClick={() => void approve(note)}
          >
            {t('requests.approve_ticked', { count: ticked.length })}
          </Button>
          <Button
            size="small"
            color="error"
            disabled={decide.isPending}
            onClick={() => {
              decide.mutate({ batchId, videoIds: [], note });
            }}
          >
            {t('requests.decline_all')}
          </Button>
        </>
      )}
      more={null}
    />
  );
}

/** One of them: its title opening it on twitch.tv, its date and length, and
 *  what OptiGate saw in its stream. */
function BatchItem({
  request,
  labels,
  ticked,
  onTick,
}: {
  request: TwitchRequest;
  labels: TwitchLabel[];
  ticked: boolean;
  onTick: (on: boolean) => void;
}) {
  const t = useTwitchText();
  const { title, broadcast } = request;
  const length = broadcast && formatDuration(broadcast.duration_s);
  return (
    <Stack component="li" direction="row" sx={{ alignItems: 'flex-start', gap: 1 }}>
      <Checkbox
        size="small"
        checked={ticked}
        disabled={!broadcast}
        slotProps={{ input: { 'aria-label': t('requests.tick_named', { title }) } }}
        onChange={(e) => {
          onTick(e.target.checked);
        }}
        sx={{ p: 0.25 }}
      />
      <Stack spacing={0.5} sx={{ minWidth: 0 }}>
        {broadcast ? (
          <>
            <span>
              <Link href={broadcast.url} target="_blank" rel="noopener noreferrer">
                {title}
              </Link>
            </span>
            <Hint component="div">
              <Timestamp value={broadcast.created_at} />
              {length && ` · ${length}`}
            </Hint>
            <BroadcastSeen broadcast={broadcast} labels={labels} />
          </>
        ) : (
          <>
            <span>{title}</span>
            <Alert severity="info" icon={false} sx={{ py: 0 }}>
              {t('requests.batch_gone')}
            </Alert>
          </>
        )}
      </Stack>
    </Stack>
  );
}
