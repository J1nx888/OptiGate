import Alert from '@mui/material/Alert';
import Button from '@mui/material/Button';
import { useState } from 'react';

import { useActionMutation } from '@/hooks/useActionMutation';
import { useConfirm } from '@/hooks/useConfirm';
import { sentences } from '@/pages/devices/sentences';
import { ListRow } from '@/components/rows/ListRow';
import { ApprovedRow } from '@/pages/integrations/layout/ApprovedRow';
import { useForWhom } from '@/pages/integrations/layout/useForWhom';
import { WhoRow } from '@/pages/integrations/layout/WhoRow';

import {
  twitchApi,
  type TwitchChannel,
  twitchKeys,
  type TwitchLabel,
  type TwitchPerson,
} from './api';
import { BroadcastsDialog } from './BroadcastsDialog';
import { ChannelLink } from './ChannelLink';
import { ExtraLabelsRow } from './ExtraLabelsRow';
import { labelNames } from './labels';
import { useTwitchText } from './text';

/** One approved channel: who it is for and what of it plays, and behind
 *  Change what it streams now, the streams that were refused, the labels
 *  one child may watch on it, its past broadcasts, and taking it away. */
export function ChannelRow({
  channel,
  labels,
  people,
}: {
  channel: TwitchChannel;
  labels: TwitchLabel[];
  people: TwitchPerson[];
}) {
  const t = useTwitchText();
  const confirm = useConfirm();
  const forWhom = useForWhom();
  const invalidate = [twitchKeys.view];
  const setAccess = useActionMutation({ mutationFn: twitchApi.setAccess, invalidate });
  const remove = useActionMutation({ mutationFn: twitchApi.removeChannel, invalidate });
  const block = useActionMutation({ mutationFn: twitchApi.blockChannel, invalidate });
  const { channel_id: id, display_name: title } = channel;

  const askRemove = async () => {
    const agreed = await confirm({
      body: t('channels.confirm_remove', { title }),
      confirmLabel: t('channels.remove'),
    });
    if (agreed) remove.mutate(id);
  };
  const askBlock = async () => {
    const agreed = await confirm({
      body: t('channels.confirm_block', { title }),
      confirmLabel: t('channels.block'),
      destructive: true,
    });
    if (agreed) block.mutate({ channel_id: id });
  };
  return (
    <ApprovedRow
      title={title}
      link={<ChannelLink login={channel.login}>{title}</ChannelLink>}
      state={sentences([
        forWhom(channel.access),
        channel.approved_broadcasts > 0
          ? t('rows.live_and_past', { count: channel.approved_broadcasts })
          : t('rows.live_only'),
        channel.live?.live === true && t('rows.on_air'),
        channel.alert && t('rows.alert'),
      ])}
      actions={
        <>
          <Button
            size="small"
            color="error"
            disabled={remove.isPending}
            aria-label={t('rows.remove_named', { title })}
            onClick={() => void askRemove()}
          >
            {t('channels.remove')}
          </Button>
          <Button
            size="small"
            color="error"
            disabled={block.isPending}
            aria-label={t('rows.block_named', { title })}
            onClick={() => void askBlock()}
          >
            {t('channels.block')}
          </Button>
        </>
      }
    >
      <WhoRow
        title={title}
        access={channel.access}
        busy={setAccess.isPending}
        onSave={(access) => {
          setAccess.mutate({ id, access });
        }}
      />
      <NowRow channel={channel} labels={labels} />
      <PastBroadcastsRow channel={channel} labels={labels} />
      {channel.flags && <RefusedRow channel={channel} flags={channel.flags} labels={labels} />}
      <ExtraLabelsRow channel={channel} labels={labels} people={people} />
    </ApprovedRow>
  );
}

/** What the channel streams now, as OptiGate last saw it. */
function NowRow({ channel, labels }: { channel: TwitchChannel; labels: TwitchLabel[] }) {
  const t = useTwitchText();
  const { live } = channel;
  const now = () => {
    if (!live) return t('channels.unchecked');
    if (!live.live) return t('channels.not_live');
    return sentences([
      t('channels.live_on', { title: live.title ?? '' }),
      live.category_name && t('channels.in_category', { name: live.category_name }),
      live.labels.length > 0 && t('channels.marked', { labels: labelNames(live.labels, labels) }),
    ]);
  };
  return (
    <ListRow
      hint={now()}
      actions={null}
      below={
        live?.no_category && (
          <Alert severity="warning" icon={false} sx={{ py: 0 }}>
            {t('channels.no_category')}
          </Alert>
        )
      }
    >
      {t('channels.live')}
    </ListRow>
  );
}

function PastBroadcastsRow({ channel, labels }: { channel: TwitchChannel; labels: TwitchLabel[] }) {
  const t = useTwitchText();
  const [open, setOpen] = useState(false);
  return (
    <ListRow
      hint={t('rows.past', { count: channel.approved_broadcasts })}
      actions={
        <Button
          size="small"
          variant="outlined"
          aria-label={t('broadcasts.open_for', { title: channel.display_name })}
          onClick={() => {
            setOpen(true);
          }}
        >
          {t('rows.choose')}
        </Button>
      }
    >
      {t('broadcasts.open')}
      {open && (
        <BroadcastsDialog
          channel={channel}
          labels={labels}
          onClose={() => {
            setOpen(false);
          }}
        />
      )}
    </ListRow>
  );
}

/** Its streams that were refused lately, whoever was watching. */
function RefusedRow({
  channel,
  flags,
  labels,
}: {
  channel: TwitchChannel;
  flags: NonNullable<TwitchChannel['flags']>;
  labels: TwitchLabel[];
}) {
  const t = useTwitchText();
  return (
    <ListRow
      hint={sentences([
        t('channels.flags', { count: flags.streams, days: flags.days }),
        flags.labels.length > 0 &&
          t('channels.flag_labels', { labels: labelNames(flags.labels, labels) }),
        flags.categories.length > 0 &&
          t('channels.flag_categories', { categories: flags.categories.join(', ') }),
      ])}
      actions={null}
      below={
        channel.alert && (
          <Alert severity="warning" sx={{ py: 0 }}>
            {t('channels.alert')}
          </Alert>
        )
      }
    >
      {t('channels.flags_header')}
    </ListRow>
  );
}
