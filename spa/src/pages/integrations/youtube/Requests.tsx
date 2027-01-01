import Button from '@mui/material/Button';
import Stack from '@mui/material/Stack';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';

import {
  type ChannelContent,
  type YouTubeRequest,
  youtubeApi,
  youtubeKeys,
} from '@/api/endpoints/youtube';
import { ItemLink } from '@/components/ItemLink';
import { useActionMutation } from '@/hooks/useActionMutation';

import { PreviousDeclines } from '../curated/PreviousDeclines';
import { useConfirmBlock } from '../curated/useConfirmBlock';
import { DeclineButton } from '../layout/DeclineButton';
import { RequestItem, RequestsCard } from '../layout/RequestsCard';
import { ContentSelect } from './ContentSelect';
import { LiveAnswer, LiveBadge } from './LiveAnswer';
import { defaultLiveChoice, isLiveRequest, type LiveChoice, WHAT, WHO } from './liveRequests';
import { useYouTubeText } from './text';

const EVERYONE = { is_global: true, user_ids: [], group_ids: [], device_ids: [] };

type Decision = Omit<Parameters<typeof youtubeApi.decide>[0], 'requestId'>;

export function Requests({ enabled, requests }: { enabled: boolean; requests: YouTubeRequest[] }) {
  return (
    <RequestsCard enabled={enabled}>
      {requests.map((request) =>
        isLiveRequest(request) ? (
          <LiveRequest key={request.id} request={request} />
        ) : (
          <PlainRequest key={request.id} request={request} />
        ),
      )}
    </RequestsCard>
  );
}

function useDecide(request: YouTubeRequest) {
  const decide = useActionMutation({
    mutationFn: youtubeApi.decide,
    invalidate: [youtubeKeys.view],
  });
  return {
    busy: decide.isPending,
    decide: (decision: Decision) => {
      decide.mutate({ requestId: request.id, ...decision });
    },
  };
}

/** A video or a channel. */
function PlainRequest({ request }: { request: YouTubeRequest }) {
  const { t } = useTranslation('integrations');
  const text = useYouTubeText();
  const { busy, decide } = useDecide(request);
  // Left alone, nothing is sent, so a channel that is already approved
  // keeps its own setting.
  const [content, setContent] = useState<ChannelContent>();
  return (
    <RequestItem
      request={request}
      heading={<Title request={request} />}
      about={
        <>
          <About request={request} />{' '}
          {t('youtube.requests.approve_for', { name: request.requester.name })}
        </>
      }
      previous={<PreviousDeclines text={text} previous={request.previous} />}
      answers={(note) => (
        <>
          {request.kind === 'video' && (
            <Button
              size="small"
              variant="contained"
              disabled={busy}
              onClick={() => {
                decide({ action: 'approve_video', note });
              }}
            >
              {t('youtube.requests.approve_video')}
            </Button>
          )}
          {request.channel_id && (
            <Button
              size="small"
              variant={request.kind === 'video' ? 'outlined' : 'contained'}
              disabled={busy}
              onClick={() => {
                decide({ action: 'approve_channel', note, content });
              }}
            >
              {t('youtube.requests.approve_channel')}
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
      more={
        <>
          {request.channel_id && (
            <ContentSelect
              value={content ?? 'videos'}
              label={t('youtube.requests.channel_content')}
              showLabel
              onChange={setContent}
            />
          )}
          <BlockButtons request={request} />
        </>
      }
    />
  );
}

/** A stream on air or coming up, or all of a channel's live streams (internal #310). */
function LiveRequest({ request }: { request: YouTubeRequest }) {
  const { t } = useTranslation('integrations');
  const text = useYouTubeText();
  const { busy, decide } = useDecide(request);
  const [choice, setChoice] = useState<LiveChoice>(defaultLiveChoice(request));
  const { name } = request.requester;

  const allow = (note: string | undefined) => {
    if (choice.what === WHAT.stream) {
      decide({ action: 'approve_video', note });
    } else {
      decide({
        action: 'approve_live',
        note,
        ...(choice.who === WHO.everyone && { access: EVERYONE }),
      });
    }
  };
  const effect = () => {
    if (choice.what === WHAT.stream) return t('youtube.requests.live.stream_hint', { name });
    return choice.who === WHO.asker
      ? t('youtube.requests.live.asker_hint', { name })
      : t('youtube.requests.live.everyone_hint');
  };
  return (
    <RequestItem
      request={request}
      heading={
        <Stack direction="row" useFlexGap sx={{ flexWrap: 'wrap', gap: 1, alignItems: 'center' }}>
          <Title request={request} />
          <LiveBadge request={request} />
        </Stack>
      }
      about={
        <>
          <About request={request} /> {effect()}
        </>
      }
      previous={<PreviousDeclines text={text} previous={request.previous} />}
      answers={(note) => (
        <>
          <Button
            size="small"
            variant="contained"
            disabled={busy}
            onClick={() => {
              allow(note);
            }}
          >
            {t('youtube.requests.live.allow')}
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
        <>
          <LiveAnswer request={request} value={choice} onChange={setChoice} />
          <BlockButtons request={request} />
        </>
      }
    />
  );
}

function Title({ request }: { request: YouTubeRequest }) {
  return (
    <ItemLink
      integration="youtube"
      kind={request.kind === 'live' ? 'channel' : request.kind}
      id={request.target_id}
    >
      {request.title}
    </ItemLink>
  );
}

/** What kind of thing it is, and from which channel. */
function About({ request }: { request: YouTubeRequest }) {
  const { t } = useTranslation('integrations');
  const kind = t(`youtube.requests.kind.${request.live_state ? 'stream' : request.kind}`);
  if (request.kind !== 'video' || !request.channel_title) return <>{kind}.</>;
  return (
    <>
      {kind} {t('youtube.rows.from')}{' '}
      <ItemLink integration="youtube" kind="channel" id={request.channel_id}>
        {request.channel_title}
      </ItemLink>
      .
    </>
  );
}

/** Blocks what was asked for, or its channel; that declines the request,
 *  and any other waiting for the same thing. */
function BlockButtons({ request }: { request: YouTubeRequest }) {
  const { t } = useTranslation('integrations');
  const confirmBlock = useConfirmBlock(useYouTubeText());
  const block = useActionMutation({
    mutationFn: youtubeApi.block,
    invalidate: [youtubeKeys.view],
  });
  const ask = async (kind: 'video' | 'channel', target: string, title: string) => {
    if (await confirmBlock(title)) block.mutate({ kind, target });
  };
  const isVideo = request.kind === 'video';
  const channel = isVideo ? request.channel_id : request.target_id;
  const channelTitle = isVideo ? (request.channel_title ?? request.title) : request.title;
  return (
    <Stack direction="row" useFlexGap sx={{ flexWrap: 'wrap', gap: 1 }}>
      {isVideo && (
        <Button
          size="small"
          color="error"
          disabled={block.isPending}
          onClick={() => void ask('video', request.target_id, request.title)}
        >
          {t('youtube.requests.block')}
        </Button>
      )}
      {channel && (
        <Button
          size="small"
          color="error"
          disabled={block.isPending}
          onClick={() => void ask('channel', channel, channelTitle)}
        >
          {t('youtube.requests.block_channel')}
        </Button>
      )}
    </Stack>
  );
}
