import Button from '@mui/material/Button';
import { useTranslation } from 'react-i18next';
import { Link as RouterLink } from 'react-router';

import { AWAY_INVALIDATE, awayApi } from '@/api/endpoints/awayFromHome';
import type { Home, WaitingTimeRequest } from '@/api/endpoints/home';
import { reportApi, type ReportRow } from '@/api/endpoints/report';
import { youtubeApi, youtubeKeys, type YouTubeRequest } from '@/api/endpoints/youtube';
import { useFolderRequestText } from '@/components/shell/navAlerts';
import { Timestamp } from '@/components/Timestamp';
import { useActionMutation } from '@/hooks/useActionMutation';
import { GrantChoices } from '@/pages/devices/GrantChoices';
import { ownScope } from '@/pages/report/ownScope';
import { REPORT_INVALIDATE, useApprove } from '@/pages/report/useApprove';
import { WidenDialog } from '@/pages/report/WidenDialog';

import { ListRow } from '@/components/rows/ListRow';

/** What children asked for (time, sites, videos), one row each with its
 *  answers. Goes inside a ListRows. */
export function RequestRows({ home }: { home: Home }) {
  return (
    <>
      {home.time_requests.map((request) => (
        <TimeRow key={request.id} request={request} />
      ))}
      <SiteRows rows={home.site_requests} />
      {home.youtube_requests.map((request) => (
        <VideoRow key={request.id} request={request} />
      ))}
      {Object.entries(home.folder_requests).map(([folder, waiting]) => (
        <FolderRow key={folder} folder={folder} count={waiting} />
      ))}
    </>
  );
}

function TimeRow({ request }: { request: WaitingTimeRequest }) {
  const { t } = useTranslation(['home', 'away']);
  const answer = useActionMutation({
    mutationFn: awayApi.answerTimeRequest,
    invalidate: AWAY_INVALIDATE,
  });
  const reply = (minutes: number | null) => {
    answer.mutate({ deviceId: request.device_id, requestId: request.id, minutes });
  };
  const what = request.label ?? t('away:limits.whole_phone');
  return (
    <ListRow
      hint={<Timestamp value={request.created_at} />}
      actions={
        <>
          <GrantChoices
            name={what}
            busy={answer.isPending}
            label={(minutes) => t('away:limits.grant', { minutes })}
            onGrant={reply}
          />
          <No
            busy={answer.isPending}
            label={t('requests.no_time_aria', { name: request.person })}
            onClick={() => {
              reply(null);
            }}
          />
        </>
      }
    >
      {t('away:limits.asks', { name: request.person, what })}
    </ListRow>
  );
}

/** Sites asked for on the block page or the Kids Dashboard. A request without
 *  a child or a device can only be allowed for everyone. */
function SiteRows({ rows }: { rows: ReportRow[] }) {
  const { t } = useTranslation(['home', 'report']);
  const { approve, pending, widen, closeWiden } = useApprove();
  const dismiss = useActionMutation({
    mutationFn: reportApi.dismiss,
    invalidate: REPORT_INVALIDATE,
  });

  return (
    <>
      {rows.map((row) => {
        const who = row.person ?? row.device_label ?? row.device_mac ?? t('requests.someone');
        const what = row.series_name ?? row.domain;
        const scope = ownScope(row);
        const onePage = row.reason === 'path_not_allowed';
        return (
          <ListRow
            key={row.id}
            hint={
              <>
                {row.series_name ? `${row.domain} · ` : row.path && `${row.path} · `}
                <Timestamp value={row.approval_requested_at} />
                {row.asked_from_kids && ` · ${t('requests.asked_from_kids')}`}
              </>
            }
            actions={
              <>
                {scope && (
                  <Button
                    size="small"
                    variant="contained"
                    disabled={pending}
                    onClick={() => {
                      approve({ log_id: row.id, scope });
                    }}
                  >
                    {onePage
                      ? t('report:allow.review_path')
                      : t('requests.allow_for', { name: who })}
                  </Button>
                )}
                {!onePage && (
                  <Button
                    size="small"
                    disabled={pending}
                    aria-label={t('requests.allow_everyone_aria', { what })}
                    onClick={() => {
                      approve({ log_id: row.id, scope: 'global' });
                    }}
                  >
                    {t('requests.allow_everyone')}
                  </Button>
                )}
                <No
                  busy={dismiss.isPending}
                  label={t('requests.no_aria', { what })}
                  onClick={() => {
                    dismiss.mutate(row.id);
                  }}
                />
              </>
            }
          >
            {t('requests.asks_site', { name: who, what })}
          </ListRow>
        );
      })}
      {widen && (
        <WidenDialog
          widen={widen}
          busy={pending}
          onClose={closeWiden}
          onConfirm={() => {
            approve({ ...widen.input, widen_to: widen.offer.parent });
          }}
        />
      )}
    </>
  );
}

const YOUTUBE_ALLOW = {
  video: 'approve_video',
  channel: 'approve_channel',
  live: 'approve_live',
} as const;

function VideoRow({ request }: { request: YouTubeRequest }) {
  const { t } = useTranslation('home');
  const decide = useActionMutation({
    mutationFn: youtubeApi.decide,
    invalidate: [youtubeKeys.view],
  });
  const answer = (action: (typeof YOUTUBE_ALLOW)[keyof typeof YOUTUBE_ALLOW] | 'decline') => {
    decide.mutate({ requestId: request.id, action });
  };
  return (
    <ListRow
      hint={
        <>
          {request.kind === 'video' && request.channel_title && `${request.channel_title} · `}
          <Timestamp value={request.created_at} />
        </>
      }
      actions={
        <>
          <Button
            size="small"
            variant="contained"
            aria-label={t('requests.allow_aria', { what: request.title })}
            disabled={decide.isPending}
            onClick={() => {
              answer(YOUTUBE_ALLOW[request.kind]);
            }}
          >
            {t('requests.allow')}
          </Button>
          <No
            busy={decide.isPending}
            label={t('requests.no_aria', { what: request.title })}
            onClick={() => {
              answer('decline');
            }}
          />
          <More to="/integrations/youtube" what={request.title} />
        </>
      }
    >
      {t(`requests.asks_${request.kind}`, { name: request.requester.name, what: request.title })}
    </ListRow>
  );
}

/** An integration folder's requests are answered on its own page. */
function FolderRow({ folder, count }: { folder: string; count: number }) {
  const { t } = useTranslation('home');
  const text = useFolderRequestText()(folder, count);
  return (
    <ListRow
      actions={
        <Button
          size="small"
          variant="contained"
          component={RouterLink}
          to={`/integrations/${folder}`}
          aria-label={t('requests.review_aria', { what: text })}
        >
          {t('requests.review')}
        </Button>
      }
    >
      {text}
    </ListRow>
  );
}

function No({ busy, label, onClick }: { busy: boolean; label: string; onClick: () => void }) {
  const { t } = useTranslation('home');
  return (
    <Button size="small" disabled={busy} aria-label={label} onClick={onClick}>
      {t('requests.no')}
    </Button>
  );
}

function More({ to, what }: { to: string; what: string }) {
  const { t } = useTranslation('home');
  return (
    <Button
      size="small"
      component={RouterLink}
      to={to}
      aria-label={t('requests.more_aria', { what })}
    >
      {t('requests.more')}
    </Button>
  );
}
