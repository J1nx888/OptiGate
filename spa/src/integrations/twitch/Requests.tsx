import Alert from '@mui/material/Alert';
import Button from '@mui/material/Button';
import Link from '@mui/material/Link';
import type { ReactNode } from 'react';

import { Hint } from '@/components/SectionCard';
import { useActionMutation } from '@/hooks/useActionMutation';
import { PreviousDeclines } from '@/pages/integrations/curated/PreviousDeclines';
import { useConfirmBlock } from '@/pages/integrations/curated/useConfirmBlock';
import { DeclineButton } from '@/pages/integrations/layout/DeclineButton';
import { RequestItem, RequestsCard } from '@/pages/integrations/layout/RequestsCard';

import { twitchApi, twitchKeys, type TwitchLabel, type TwitchRequest } from './api';
import { inBatches } from './batches';
import { BatchRequest } from './BatchRequest';
import { BroadcastSeen } from './BroadcastSeen';
import { ChannelLink } from './ChannelLink';
import { labelNames } from './labels';
import { useTwitchText } from './text';
import { blockedCategories, useConfirmBlockedCategories } from './useConfirmBlockedCategories';

type Decision = Omit<Parameters<typeof twitchApi.decide>[0], 'requestId'>;

/** What the children asked for: a channel, one stream of an approved
 *  channel that was refused, or past broadcasts, one or several at once. */
export function Requests({
  enabled,
  requests,
  labels,
}: {
  enabled: boolean;
  requests: TwitchRequest[];
  labels: TwitchLabel[];
}) {
  return (
    <RequestsCard enabled={enabled}>
      {inBatches(requests).flatMap((batch) => {
        const [request] = batch;
        if (!request) return [];
        if (request.batch_id) {
          return <BatchRequest key={request.id} request={request} batch={batch} labels={labels} />;
        }
        const Item = ITEMS[request.kind];
        return <Item key={request.id} request={request} labels={labels} />;
      })}
    </RequestsCard>
  );
}

interface ItemProps {
  request: TwitchRequest;
  labels: TwitchLabel[];
}

const ITEMS = {
  channel: ChannelRequest,
  stream: StreamRequest,
  broadcast: BroadcastRequest,
};

function useDecide(request: TwitchRequest) {
  const decide = useActionMutation({
    mutationFn: twitchApi.decide,
    invalidate: [twitchKeys.view],
  });
  return {
    busy: decide.isPending,
    decide: (decision: Decision) => {
      decide.mutate({ requestId: request.id, ...decision });
    },
  };
}

function ChannelRequest({ request }: ItemProps) {
  const t = useTwitchText();
  const { busy, decide } = useDecide(request);
  const confirmBlock = useConfirmBlock(t);
  const block = useActionMutation({
    mutationFn: twitchApi.blockChannel,
    invalidate: [twitchKeys.view],
  });
  const askBlock = async () => {
    if (await confirmBlock(request.title)) block.mutate({ channel_id: request.target_id });
  };
  return (
    <RequestItem
      request={request}
      heading={<ChannelLink login={request.login}>{request.title}</ChannelLink>}
      about={
        <>
          {t('requests.kind.channel')}.{' '}
          {t('requests.channel_for', { name: request.requester.name })}
        </>
      }
      previous={<PreviousDeclines text={t} previous={request.previous} />}
      answers={(note) => (
        <>
          <Button
            size="small"
            variant="contained"
            disabled={busy}
            onClick={() => {
              decide({ action: 'approve_channel', note });
            }}
          >
            {t('requests.approve_channel')}
          </Button>
          <DeclineButton
            busy={busy}
            onDecline={() => {
              decide({ action: 'decline', note });
            }}
          />
        </>
      )}
      more={
        <Button
          size="small"
          color="error"
          disabled={block.isPending}
          onClick={() => void askBlock()}
        >
          {t('requests.block_channel')}
        </Button>
      }
    />
  );
}

/** A stream that was refused, which can be allowed only while it is on. */
function StreamRequest({ request, labels }: ItemProps) {
  const t = useTwitchText();
  const { busy, decide } = useDecide(request);
  const { name } = request.requester;
  const reasons = [
    ...(request.labels.length > 0 ? [labelNames(request.labels, labels)] : []),
    ...(request.category_id
      ? [t('requests.category_reason', { name: request.category_name ?? request.category_id })]
      : []),
  ].join('; ');
  return (
    <RequestItem
      request={request}
      heading={<OfChannel request={request}>{request.title}</OfChannel>}
      about={
        <>
          {t('requests.kind.stream')}. {t('requests.refused_for', { reasons })}.{' '}
          {request.stream_live && t('requests.covers', { name })}
        </>
      }
      previous={
        <>
          {!request.stream_live && (
            <Alert severity="info" icon={false} sx={{ py: 0 }}>
              {t('requests.ended')}
            </Alert>
          )}
          <PreviousDeclines text={t} previous={request.previous} />
        </>
      }
      answers={(note) => (
        <>
          {request.stream_live && (
            <Button
              size="small"
              variant="contained"
              disabled={busy}
              onClick={() => {
                decide({ action: 'allow_stream', note });
              }}
            >
              {t('requests.allow_stream')}
            </Button>
          )}
          <DeclineButton
            busy={busy}
            onDecline={() => {
              decide({ action: 'decline', note });
            }}
          />
        </>
      )}
      more={request.labels.length > 0 && <Hint>{t('requests.standing', { name })}</Hint>}
    />
  );
}

/** One past broadcast, for everyone who has its channel (internal #332). */
function BroadcastRequest({ request, labels }: ItemProps) {
  const t = useTwitchText();
  const { busy, decide } = useDecide(request);
  const confirmBlocked = useConfirmBlockedCategories();
  const { broadcast } = request;

  const approve = async (note: string | undefined) => {
    if (!broadcast || !(await confirmBlocked([broadcast]))) return;
    decide({
      action: 'approve_broadcast',
      note,
      confirmBlocked: blockedCategories(broadcast).length > 0,
    });
  };
  return (
    <RequestItem
      request={request}
      heading={
        <OfChannel request={request}>
          {broadcast ? (
            <Link href={broadcast.url} target="_blank" rel="noopener noreferrer">
              {request.title}
            </Link>
          ) : (
            request.title
          )}
        </OfChannel>
      }
      about={
        <>
          {t('requests.kind.broadcast')}. {broadcast && t('requests.broadcast_for_everyone')}
        </>
      }
      previous={
        <>
          {broadcast ? (
            <BroadcastSeen broadcast={broadcast} labels={labels} />
          ) : (
            <Alert severity="info" icon={false} sx={{ py: 0 }}>
              {t('requests.broadcast_gone')}
            </Alert>
          )}
          <PreviousDeclines text={t} previous={request.previous} />
        </>
      }
      answers={(note) => (
        <>
          {broadcast && (
            <Button
              size="small"
              variant="contained"
              disabled={busy}
              onClick={() => void approve(note)}
            >
              {t('requests.approve_broadcast')}
            </Button>
          )}
          <DeclineButton
            busy={busy}
            onDecline={() => {
              decide({ action: 'decline', note });
            }}
          />
        </>
      )}
      more={null}
    />
  );
}

/** Something of a channel's: the channel, then the thing. */
function OfChannel({ request, children }: { request: TwitchRequest; children: ReactNode }) {
  return (
    <>
      <ChannelLink login={request.login}>
        {request.channel_title ?? request.channel_id ?? ''}
      </ChannelLink>
      {' · '}
      {children}
    </>
  );
}
