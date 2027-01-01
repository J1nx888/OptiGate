import Alert from '@mui/material/Alert';
import Box from '@mui/material/Box';
import Button from '@mui/material/Button';
import Chip from '@mui/material/Chip';
import Link from '@mui/material/Link';
import Skeleton from '@mui/material/Skeleton';
import Stack from '@mui/material/Stack';
import Typography from '@mui/material/Typography';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';

import { ApiError } from '@/api/errors';
import { hasIntegrationText, useIntegrationText } from '@/integrations/text';
import { useWatchServerText } from '@/watch/useWatchServerText';

import {
  type AskState,
  type KidRequest,
  kidsActions,
  kidsKeys,
  type RecentBlock,
  useRequestsQuery,
} from './api';

const WATCH_URL = '/watch';

/** Requests waiting on one section of the Watch page, and its tab. The
 *  section's name is its folder's own `nav` text. */
function SectionWaiting({ section, count }: { section: string; count: number }) {
  const { t } = useTranslation('kids');
  const name = useIntegrationText(section)('nav');
  return (
    <Typography sx={{ mt: 3 }}>
      {t('requests.integration', { count, name })}{' '}
      <Link href={`${WATCH_URL}#${encodeURIComponent(section)}`}>
        {t('requests.integration_open')}
      </Link>
    </Typography>
  );
}

/** What a row is called: the show when there is one, else, for an
 *  integration folder's row, the folder's word for an unnamed one, else
 *  the site. */
function useTitleOf(integration: string | undefined) {
  const folderText = useIntegrationText(integration ?? '');
  return (item: { site: string; show: string | null }): string =>
    item.show ??
    (integration && hasIntegrationText(integration, 'kids.recent.unnamed')
      ? folderText('kids.recent.unnamed')
      : item.site);
}

function integrationOf(item: RecentBlock): string | undefined {
  return item.cause.kind === 'integration' ? item.cause.integration : undefined;
}

/** "Ask a parent" for one thing, or what became of asking. */
export function AskControl({
  ask,
  name,
  busy,
  onAsk,
}: {
  ask: AskState | null;
  name: string;
  busy: boolean;
  onAsk: () => void;
}) {
  const { t } = useTranslation('kids');

  if (ask === 'can') {
    return (
      <Button
        variant="contained"
        size="small"
        loading={busy}
        onClick={onAsk}
        aria-label={t('ask.button_for', { name })}
      >
        {t('ask.button')}
      </Button>
    );
  }

  if (ask === 'waiting') return <Chip size="small" color="warning" label={t('ask.waiting')} />;
  if (ask === 'declined') return <Typography variant="body2">{t('ask.declined')}</Typography>;
  return null;
}

/** "Recently blocked on this device", each with a way to ask for it. */
export function RecentBlocks() {
  const { t } = useTranslation('kids');
  const serverText = useWatchServerText();
  const queryClient = useQueryClient();
  const requests = useRequestsQuery();
  const ask = useMutation({
    mutationFn: kidsActions.askRecent,
    onSettled: () => queryClient.invalidateQueries({ queryKey: kidsKeys.requests }),
  });

  if (!requests.data || requests.data.recent.length === 0) return null;

  return (
    <Box component="section" aria-labelledby="kids-recent-heading" sx={{ mt: 4 }}>
      <Typography id="kids-recent-heading" variant="h6" component="h2" sx={{ mb: 1 }}>
        {t('recent.title')}
      </Typography>
      {ask.error instanceof ApiError && (
        <Alert severity="warning" sx={{ mb: 1 }}>
          {serverText(ask.error)}
        </Alert>
      )}
      <Stack component="ul" spacing={1} sx={{ listStyle: 'none', p: 0, m: 0 }}>
        {requests.data.recent.map((item) => (
          <RecentRow
            key={item.id}
            item={item}
            busy={ask.isPending && ask.variables === item.id}
            onAsk={() => {
              ask.mutate(item.id);
            }}
          />
        ))}
      </Stack>
    </Box>
  );
}

function RecentRow({ item, busy, onAsk }: { item: RecentBlock; busy: boolean; onAsk: () => void }) {
  const { t } = useTranslation('kids');
  const { cause } = item;
  const integration = integrationOf(item);
  const folderText = useIntegrationText(integration ?? '');
  const title = useTitleOf(integration)(item);
  const why =
    cause.kind === 'integration'
      ? folderText(`kids.recent.${cause.detail ?? 'join'}`, { name: cause.name })
      : t(`recent.cause.${cause.kind}`, { name: cause.name });

  return (
    <Stack
      component="li"
      direction="row"
      spacing={1}
      sx={{
        alignItems: 'center',
        justifyContent: 'space-between',
        borderBottom: 1,
        borderColor: 'divider',
        pb: 1,
      }}
    >
      <Box sx={{ minWidth: 0 }}>
        <Typography sx={{ overflowWrap: 'anywhere' }}>{title}</Typography>
        <Typography variant="body2" color="text.secondary">
          {why}
        </Typography>
      </Box>
      <AskControl ask={item.ask} name={title} busy={busy} onAsk={onAsk} />
    </Stack>
  );
}

export function RequestsScreen() {
  const { t } = useTranslation('kids');
  const requests = useRequestsQuery();

  return (
    <>
      <Typography variant="h5" component="h1" sx={{ mb: 2 }}>
        {t('requests.title')}
      </Typography>
      {requests.isPending && <Skeleton variant="rounded" height={96} />}
      {requests.isError && <Alert severity="error">{t('errors.unreachable')}</Alert>}
      {requests.data && (
        <>
          {requests.data.requests.length === 0 ? (
            <Typography color="text.secondary">{t('requests.empty')}</Typography>
          ) : (
            <Stack component="ul" spacing={1} sx={{ listStyle: 'none', p: 0, m: 0 }}>
              {requests.data.requests.map((request) => (
                <RequestRow key={request.id} request={request} />
              ))}
            </Stack>
          )}
          {requests.data.youtube_waiting > 0 && (
            <Typography sx={{ mt: 3 }}>
              {t('requests.youtube', { count: requests.data.youtube_waiting })}{' '}
              <Link href={WATCH_URL}>{t('requests.youtube_open')}</Link>
            </Typography>
          )}
          {Object.entries(requests.data.integration_waiting ?? {})
            .filter(([, count]) => count > 0)
            .map(([section, count]) => (
              <SectionWaiting key={section} section={section} count={count} />
            ))}
        </>
      )}
    </>
  );
}

const STATE_COLORS = { waiting: 'warning', approved: 'success', declined: 'default' } as const;

function RequestRow({ request }: { request: KidRequest }) {
  const { t } = useTranslation('kids');
  const folderText = useIntegrationText(request.integration ?? '');
  const title = useTitleOf(request.integration)(request);
  // What to do now that a parent said yes, when the folder says.
  const next =
    request.integration &&
    request.state === 'approved' &&
    hasIntegrationText(request.integration, 'kids.request.approved')
      ? folderText('kids.request.approved')
      : null;

  return (
    <Stack
      component="li"
      direction="row"
      spacing={1}
      sx={{
        alignItems: 'center',
        justifyContent: 'space-between',
        borderBottom: 1,
        borderColor: 'divider',
        pb: 1,
      }}
    >
      <Box sx={{ minWidth: 0 }}>
        <Typography sx={{ overflowWrap: 'anywhere' }}>{title}</Typography>
        {next && (
          <Typography variant="body2" color="text.secondary">
            {next}
          </Typography>
        )}
      </Box>
      <Chip
        size="small"
        variant={request.state === 'declined' ? 'outlined' : 'filled'}
        color={STATE_COLORS[request.state]}
        label={t(`requests.state.${request.state}`)}
      />
    </Stack>
  );
}
