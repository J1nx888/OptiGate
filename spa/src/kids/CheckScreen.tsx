import Alert from '@mui/material/Alert';
import AlertTitle from '@mui/material/AlertTitle';
import Box from '@mui/material/Box';
import Button from '@mui/material/Button';
import Link from '@mui/material/Link';
import Stack from '@mui/material/Stack';
import TextField from '@mui/material/TextField';
import Typography from '@mui/material/Typography';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { DateTime } from 'luxon';
import { type SyntheticEvent, useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';

import { ApiError } from '@/api/errors';
import { formatTimeIn } from '@/datetime/format';
import { useWatchServerText } from '@/watch/useWatchServerText';

import { type AskState, type CheckAnswer, kidsActions, kidsKeys } from './api';
import { AskControl, RecentBlocks } from './RequestsScreen';
import { YouTubeAnswer } from './YouTubeAnswer';

/** The server keeps the host name only; this is its own limit on what is typed. */
const MAX_INPUT = 2048;

/** A site address is not prose: no capitals, corrections or spell check. */
const SITE_INPUT = {
  maxLength: MAX_INPUT,
  inputMode: 'url',
  autoCapitalize: 'none',
  autoCorrect: 'off',
  spellCheck: false,
} as const;

interface CheckScreenProps {
  zone: string;
  /** The site a block page sent the child here about: looked up once, on arrival. */
  arrivedFor?: string;
}

export function CheckScreen({ zone, arrivedFor = '' }: CheckScreenProps) {
  const { t } = useTranslation('kids');
  const serverText = useWatchServerText();
  const [site, setSite] = useState(arrivedFor.slice(0, MAX_INPUT));
  const [missing, setMissing] = useState(false);
  const queryClient = useQueryClient();
  const check = useMutation({ mutationFn: kidsActions.check });
  const ask = useMutation({
    mutationFn: kidsActions.askSite,
    onSettled: () => queryClient.invalidateQueries({ queryKey: kidsKeys.requests }),
  });
  const lookedUpOnArrival = useRef(false);
  const { mutate: lookUp } = check;

  useEffect(() => {
    const arrived = arrivedFor.trim().slice(0, MAX_INPUT);

    if (!arrived || lookedUpOnArrival.current) return;

    lookedUpOnArrival.current = true;
    lookUp(arrived);
  }, [arrivedFor, lookUp]);

  // Asking does not check again: the answer on screen learns the new state.
  const asked = ask.data && ask.data.site === check.data?.host ? ask.data.ask : null;

  function submit(event: SyntheticEvent) {
    event.preventDefault();
    const typed = site.trim();

    setMissing(!typed);
    ask.reset();
    if (typed) check.mutate(typed);
  }

  const refusal = check.error instanceof ApiError ? serverText(check.error) : null;
  const problem = missing ? t('check.empty') : refusal;

  return (
    <>
      <Typography variant="h5" component="h1">
        {t('check.title')}
      </Typography>
      <Typography color="text.secondary" sx={{ mt: 0.5, mb: 2 }}>
        {t('check.intro')}
      </Typography>
      <Box component="form" role="search" onSubmit={submit} noValidate>
        <Stack direction="row" spacing={1} sx={{ alignItems: 'flex-start' }}>
          <TextField
            fullWidth
            label={t('check.label')}
            placeholder={t('check.placeholder')}
            value={site}
            onChange={(event) => {
              setSite(event.target.value);
              setMissing(false);
            }}
            error={Boolean(problem)}
            helperText={problem}
            slotProps={{ htmlInput: SITE_INPUT }}
          />
          <Button type="submit" variant="contained" size="large" loading={check.isPending}>
            {t('check.submit')}
          </Button>
        </Stack>
      </Box>
      {check.data?.youtube && <YouTubeAnswer answer={check.data.youtube} />}
      {check.data && !check.data.youtube && (
        <Answer
          answer={check.data}
          zone={zone}
          ask={asked ?? check.data.ask}
          asking={ask.isPending}
          refused={ask.error instanceof ApiError ? serverText(ask.error) : null}
          onAsk={() => {
            ask.mutate(check.data.host);
          }}
        />
      )}
      <RecentBlocks />
    </>
  );
}

interface AnswerProps {
  answer: CheckAnswer;
  zone: string;
  ask: AskState | null;
  asking: boolean;
  refused: string | null;
  onAsk: () => void;
}

function Answer({ answer, zone, ask, asking, refused, onAsk }: AnswerProps) {
  const { t } = useTranslation('kids');
  const { host, cause } = answer;
  const until = answer.until
    ? t('check.blocked_now.until', {
        time: formatTimeIn(DateTime.fromISO(answer.until, { zone: 'utc' }).setZone(zone)),
      })
    : null;

  return (
    <Box sx={{ mt: 3 }} aria-live="polite">
      {answer.verdict === 'allowed' && (
        <Alert severity="success">
          <AlertTitle>{t('check.allowed.title', { host })}</AlertTitle>
          {answer.lists_checked ? t('check.allowed.body') : t('check.allowed.body_rules_only')}
        </Alert>
      )}
      {answer.verdict === 'not_filtered' && (
        <Alert severity="info">
          <AlertTitle>{t('check.not_filtered.title')}</AlertTitle>
          {t('check.not_filtered.body')}
        </Alert>
      )}
      {answer.verdict === 'watch_page' && (
        <Alert severity="info">
          <AlertTitle>
            {t('check.watch_page.title', { service: answer.service ?? host })}
          </AlertTitle>
          {t('check.watch_page.body', { service: answer.service ?? host })}{' '}
          {answer.url && <Link href={answer.url}>{t('check.watch_page.open')}</Link>}
        </Alert>
      )}
      {answer.verdict === 'blocked' && cause && (
        <Alert severity="error">
          <AlertTitle>{t('check.blocked.title', { host })}</AlertTitle>
          {cause.kind === 'category' && t('check.blocked.category', { name: cause.name })}
          {cause.kind === 'domain' && t('check.blocked.domain')}
          {cause.kind === 'safety_filter' && t('check.blocked.safety_filter')}
          {cause.kind === 'paused' && t('check.blocked.paused')}
          {cause.kind === 'needs_certificate' && t('check.blocked.needs_certificate')}
          {ask && (
            <Box sx={{ mt: 1.5 }}>
              <AskControl ask={ask} name={host} busy={asking} onAsk={onAsk} />
            </Box>
          )}
          {refused && (
            <Typography variant="body2" sx={{ mt: 1 }}>
              {refused}
            </Typography>
          )}
        </Alert>
      )}
      {answer.verdict === 'unknown' && (
        <Alert severity="warning">
          <AlertTitle>{t('check.unknown.title', { host })}</AlertTitle>
          {t('check.unknown.body')}
        </Alert>
      )}
      {answer.verdict === 'blocked_now' && cause && (
        <Alert severity="warning">
          <AlertTitle>{t('check.blocked_now.title', { host })}</AlertTitle>
          {cause.kind === 'lockout'
            ? t('check.blocked_now.lockout', { name: cause.name })
            : t('check.blocked_now.schedule', { name: cause.name, category: cause.category })}
          {until && ` ${until}`}
        </Alert>
      )}
      {!answer.enforced && answer.verdict !== 'not_filtered' && (
        <Typography variant="body2" color="text.secondary" sx={{ mt: 1 }}>
          {t('check.not_enforced')}
        </Typography>
      )}
    </Box>
  );
}
