import Alert from '@mui/material/Alert';
import Box from '@mui/material/Box';
import Button from '@mui/material/Button';
import Chip from '@mui/material/Chip';
import Stack from '@mui/material/Stack';
import Typography from '@mui/material/Typography';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';

import type { ApiError } from '@/api/errors';
import type { Notice } from '@/api/types';

import { type RequestStatus, useRequestsQuery, watchActions, watchKeys } from './api';
import { ListSkeleton } from './Loading';
import { useWatchServerText } from './useWatchServerText';

const COLOR: Record<RequestStatus, 'default' | 'success' | 'warning'> = {
  pending: 'default',
  approved: 'success',
  declined: 'warning',
};

/** "My requests", a page of its own (owner request 2026-10-03): what the
 *  kid asked for and what a parent answered. A waiting request can be
 *  cancelled; an answered one can be dismissed so the list doesn't grow
 *  for ever. */
export function RequestsPage({
  onBack,
  onToast,
}: {
  onBack: () => void;
  onToast: (text: string) => void;
}) {
  const { t } = useTranslation('watch');
  const serverText = useWatchServerText();
  const queryClient = useQueryClient();
  const requests = useRequestsQuery();
  const done = {
    onSuccess: async (notice: Notice) => {
      onToast(serverText(notice));
      await queryClient.invalidateQueries({ queryKey: watchKeys.requests });
    },
    onError: (error: ApiError) => {
      onToast(serverText(error));
    },
  };
  const cancel = useMutation<Notice, ApiError, number>({
    mutationFn: watchActions.cancelRequest,
    ...done,
  });
  const dismiss = useMutation<Notice, ApiError, number>({
    mutationFn: watchActions.dismissRequest,
    ...done,
  });
  const dismissAll = useMutation<Notice, ApiError>({
    mutationFn: watchActions.dismissAnswered,
    ...done,
  });
  const busy = cancel.isPending || dismiss.isPending || dismissAll.isPending;
  const items = requests.data ?? [];
  const answered = items.filter((r) => r.status !== 'pending').length;
  return (
    <section aria-labelledby="watch-requests-title">
      <Button onClick={onBack} sx={{ mb: 1 }}>
        {t('search.back')}
      </Button>
      <Stack
        direction="row"
        spacing={1}
        useFlexGap
        sx={{ alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', mb: 1 }}
      >
        <Typography id="watch-requests-title" variant="h6" component="h2">
          {t('requests.title')}
        </Typography>
        {answered > 1 && (
          <Button
            size="small"
            disabled={busy}
            onClick={() => {
              dismissAll.mutate();
            }}
          >
            {t('requests.dismiss_all')}
          </Button>
        )}
      </Stack>
      {requests.isPending ? (
        <ListSkeleton />
      ) : requests.isError ? (
        <Alert severity="error">{t('errors.generic')}</Alert>
      ) : items.length === 0 ? (
        <Alert severity="info">{t('requests.empty')}</Alert>
      ) : (
        <Stack component="ul" spacing={1} sx={{ listStyle: 'none', p: 0, m: 0 }}>
          {items.map((r) => (
            <Box
              component="li"
              key={r.id}
              sx={{
                display: 'flex',
                flexWrap: 'wrap',
                alignItems: 'center',
                gap: 1,
                p: 1.5,
                border: 1,
                borderColor: 'divider',
                borderRadius: 1,
              }}
            >
              <Box sx={{ flex: '1 1 14rem', minWidth: 0 }}>
                <Typography variant="subtitle2" component="h3">
                  {r.title}
                </Typography>
                <Typography variant="body2" color="text.secondary">
                  {[
                    t(`manage.kind.${r.live_state ? 'stream' : r.kind}`),
                    r.kind === 'video' ? r.channel_title : null,
                  ]
                    .filter(Boolean)
                    .join(' · ')}
                </Typography>
                {r.parent_note && (
                  <Typography variant="body2">
                    {t('requests.note', { note: r.parent_note })}
                  </Typography>
                )}
              </Box>
              <Chip
                size="small"
                color={COLOR[r.status]}
                label={r.expired ? t('requests.status.expired') : t(`requests.status.${r.status}`)}
              />
              {r.status === 'pending' ? (
                <Button
                  size="small"
                  color="error"
                  disabled={busy}
                  aria-label={t('requests.cancel_named', { title: r.title })}
                  onClick={() => {
                    cancel.mutate(r.id);
                  }}
                >
                  {t('requests.cancel')}
                </Button>
              ) : (
                <Button
                  size="small"
                  disabled={busy}
                  aria-label={t('requests.dismiss_named', { title: r.title })}
                  onClick={() => {
                    dismiss.mutate(r.id);
                  }}
                >
                  {t('requests.dismiss')}
                </Button>
              )}
            </Box>
          ))}
        </Stack>
      )}
    </section>
  );
}
