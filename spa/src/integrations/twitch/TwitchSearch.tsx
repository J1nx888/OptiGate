import Alert from '@mui/material/Alert';
import Avatar from '@mui/material/Avatar';
import Box from '@mui/material/Box';
import Button from '@mui/material/Button';
import Chip from '@mui/material/Chip';
import Stack from '@mui/material/Stack';
import TextField from '@mui/material/TextField';
import Typography from '@mui/material/Typography';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { useId, useState } from 'react';

import type { ApiError } from '@/api/errors';
import type { Notice } from '@/api/types';
import { ListSkeleton } from '@/watch/Loading';
import { useWatchServerText } from '@/watch/useWatchServerText';

import { useTwitchText } from './text';
import {
  type TwitchSearchResponse,
  type TwitchSearchResult,
  twitchWatchActions,
  twitchWatchKeys,
  useTwitchSearchQuery,
} from './watchApi';

const MAX_QUERY_LEN = 100;

/** Twitch's channel search on the Watch page (design "Search"): only
 *  when a parent has switched it on for the viewer. A result shows the
 *  channel's name and picture, and behind "More about this channel" its
 *  About text and offline banner; it never plays, and can be asked for;
 *  one already approved goes to its row instead. `open` is the results being
 *  shown in place of the channel list. */
export function TwitchSearch({
  open,
  onOpen,
  onClose,
  onGoTo,
  onToast,
}: {
  open: boolean;
  onOpen: () => void;
  onClose: () => void;
  onGoTo: (channelId: string) => void;
  onToast: (text: string) => void;
}) {
  const t = useTwitchText();
  const serverText = useWatchServerText();
  const queryClient = useQueryClient();
  const state = useTwitchSearchQuery();
  const [draft, setDraft] = useState('');
  // Asked from these results: the answer doesn't say, the next search will.
  const [askedNow, setAskedNow] = useState<ReadonlySet<string>>(new Set());
  const found = useMutation<TwitchSearchResponse, ApiError, string>({
    mutationFn: twitchWatchActions.search,
    onSuccess: (data) => {
      queryClient.setQueryData(twitchWatchKeys.search, data.search);
    },
    onError: async () => {
      // A refused search may mean the cap or the switch changed.
      await queryClient.invalidateQueries({ queryKey: twitchWatchKeys.search });
    },
  });
  const ask = useMutation<Notice, ApiError, string>({
    mutationFn: twitchWatchActions.askChannel,
    onSuccess: async (notice, channelId) => {
      setAskedNow((before) => new Set(before).add(channelId));
      onToast(serverText(notice));
      await queryClient.invalidateQueries({ queryKey: twitchWatchKeys.requests });
    },
    onError: (error) => {
      onToast(serverText(error));
    },
  });

  if (!state.data?.enabled) return null;
  const { remaining_today: left, reason, today } = state.data;
  const usedUp = reason === 'daily_limit';
  // One of today's searches again doesn't use up a search, so it runs
  // even when they are used up.
  const searchedToday = (q: string) =>
    today.some((s) => s.toLowerCase() === q.split(/\s+/).join(' ').toLowerCase());

  const run = (q: string) => {
    setAskedNow(new Set());
    onOpen();
    found.mutate(q);
  };
  const submit = () => {
    const q = draft.trim();
    if (!q || (usedUp && !searchedToday(q))) return;
    run(q);
  };
  const close = () => {
    setDraft('');
    found.reset();
    onClose();
  };

  let results = null;
  if (open) {
    if (found.isPending) {
      results = <ListSkeleton />;
    } else if (found.isError) {
      results = <Alert severity="warning">{serverText(found.error)}</Alert>;
    } else if (found.data?.results.length === 0) {
      results = <Alert severity="info">{t('watch.search.no_results')}</Alert>;
    } else if (found.data) {
      results = (
        <Stack component="ul" spacing={1} sx={{ listStyle: 'none', p: 0, m: 0 }}>
          {found.data.results.map((result) => (
            <ResultRow
              key={result.channel_id}
              result={askedNow.has(result.channel_id) ? { ...result, asked: 'pending' } : result}
              busy={ask.isPending}
              onAsk={() => {
                ask.mutate(result.channel_id);
              }}
              onGoTo={() => {
                close();
                onGoTo(result.channel_id);
              }}
            />
          ))}
        </Stack>
      );
    }
  }

  return (
    <>
      <Box
        component="form"
        role="search"
        onSubmit={(e) => {
          e.preventDefault();
          submit();
        }}
        sx={{ mb: 2 }}
      >
        <Stack
          direction={{ xs: 'column', sm: 'row' }}
          spacing={1}
          sx={{ alignItems: { sm: 'center' } }}
        >
          <TextField
            size="small"
            label={t('watch.search.label')}
            value={draft}
            onChange={(e) => {
              setDraft(e.target.value);
            }}
            slotProps={{ htmlInput: { maxLength: MAX_QUERY_LEN } }}
            sx={{ flexGrow: 1 }}
          />
          <Button
            type="submit"
            variant="contained"
            disabled={(usedUp && !searchedToday(draft.trim())) || found.isPending}
          >
            {t('watch.search.submit')}
          </Button>
          {open && <Button onClick={close}>{t('watch.search.back')}</Button>}
        </Stack>
        {usedUp ? (
          <Typography variant="body2" color="text.secondary" sx={{ mt: 1 }}>
            {t('watch.search.used_up')}
          </Typography>
        ) : (
          left !== null && (
            <Chip size="small" sx={{ mt: 1 }} label={t('watch.search.left', { count: left })} />
          )
        )}
        {today.length > 0 && (
          <Box component="section" aria-labelledby="twitch-today-title" sx={{ mt: 1 }}>
            <Typography id="twitch-today-title" variant="body2" color="text.secondary">
              {t('watch.search.today')}
            </Typography>
            <Stack direction="row" spacing={1} useFlexGap sx={{ flexWrap: 'wrap', mt: 0.5 }}>
              {today.map((q) => (
                <Chip
                  key={q}
                  size="small"
                  variant="outlined"
                  label={q}
                  disabled={found.isPending}
                  onClick={() => {
                    setDraft(q);
                    run(q);
                  }}
                />
              ))}
            </Stack>
          </Box>
        )}
      </Box>
      {open && (
        <Box component="section" aria-labelledby="twitch-results-title">
          <Typography id="twitch-results-title" variant="h6" component="h2" sx={{ mb: 1 }}>
            {t('watch.search.title')}
          </Typography>
          {results}
        </Box>
      )}
    </>
  );
}

function ResultRow({
  result,
  busy,
  onAsk,
  onGoTo,
}: {
  result: TwitchSearchResult;
  busy: boolean;
  onAsk: () => void;
  onGoTo: () => void;
}) {
  const t = useTwitchText();
  const [more, setMore] = useState(false);
  const moreId = useId();
  return (
    <Box
      component="li"
      sx={{
        display: 'flex',
        flexWrap: 'wrap',
        alignItems: 'center',
        gap: 1.5,
        p: 1.5,
        border: 1,
        borderColor: 'divider',
        borderRadius: 1,
      }}
    >
      <Avatar src={result.picture_url ?? undefined} alt="" />
      <Box sx={{ flex: '1 1 14rem', minWidth: 0 }}>
        <Typography variant="subtitle1" component="h3">
          {result.display_name}
        </Typography>
        {result.no_category && (
          <Typography variant="body2" color="text.secondary">
            {t('watch.search.no_category')}
          </Typography>
        )}
        {!result.approved && result.asked && (
          <Typography variant="body2" color="text.secondary">
            {t(`watch.asked.${result.asked}`)}
          </Typography>
        )}
      </Box>
      <Button
        aria-expanded={more}
        aria-controls={moreId}
        aria-label={t(more ? 'watch.search.less_named' : 'watch.search.more_named', {
          name: result.display_name,
        })}
        onClick={() => {
          setMore(!more);
        }}
      >
        {t(more ? 'watch.search.less' : 'watch.search.more')}
      </Button>
      {result.approved ? (
        <Button
          aria-label={t('watch.search.go_named', { name: result.display_name })}
          onClick={onGoTo}
        >
          {t('watch.search.go')}
        </Button>
      ) : (
        result.asked !== 'pending' && (
          <Button
            disabled={busy}
            aria-label={t('watch.search.ask_named', { name: result.display_name })}
            onClick={onAsk}
          >
            {t('watch.search.ask')}
          </Button>
        )
      )}
      {more && (
        <Stack id={moreId} spacing={1} sx={{ flexBasis: '100%', minWidth: 0 }}>
          {result.banner_url && (
            <Box
              component="img"
              src={result.banner_url}
              alt=""
              sx={{ width: '100%', maxWidth: 480, borderRadius: 1, display: 'block' }}
            />
          )}
          <Typography variant="body2" sx={{ overflowWrap: 'anywhere' }}>
            {result.about ?? t('watch.search.no_about')}
          </Typography>
        </Stack>
      )}
    </Box>
  );
}
