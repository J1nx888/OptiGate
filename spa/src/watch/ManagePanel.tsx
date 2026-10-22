import Box from '@mui/material/Box';
import Button from '@mui/material/Button';
import Stack from '@mui/material/Stack';
import Typography from '@mui/material/Typography';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';

import type { ApiError } from '@/api/errors';
import type { Notice } from '@/api/types';

import { type Catalog, type RemovableKind, watchActions } from './api';
import { useWatchServerText } from './useWatchServerText';

interface Item {
  kind: RemovableKind;
  id: string;
  title: string;
}

/** The Watch page's "Manage" mode: a kid takes a channel or a directly
 *  approved video off their own page, or puts it back. It only tidies
 *  their page; approvals and other people's pages are untouched. */
export function ManagePanel({
  catalog,
  onToast,
}: {
  catalog: Catalog;
  onToast: (text: string) => void;
}) {
  const { t } = useTranslation('watch');
  const serverText = useWatchServerText();
  const client = useQueryClient();
  const options = {
    onSuccess: async (notice: Notice) => {
      onToast(serverText(notice));
      await client.invalidateQueries({ queryKey: ['watch'] });
    },
    onError: (error: ApiError) => {
      onToast(serverText(error));
    },
  };
  const remove = useMutation<Notice, ApiError, Item>({
    mutationFn: (item) => watchActions.remove({ kind: item.kind, target_id: item.id }),
    ...options,
  });
  const putBack = useMutation<Notice, ApiError, Item>({
    mutationFn: (item) => watchActions.putBack({ kind: item.kind, target_id: item.id }),
    ...options,
  });
  const busy = remove.isPending || putBack.isPending;

  const channels: Item[] = catalog.channels.map((c) => ({
    kind: 'channel',
    id: c.channel_id,
    title: c.title,
  }));
  const videos: Item[] = catalog.approved_videos.map((v) => ({
    kind: 'video',
    id: v.video_id,
    title: v.title,
  }));
  const removed: Item[] = [
    ...catalog.removed.channels.map((c): Item => ({
      kind: 'channel',
      id: c.channel_id,
      title: c.title,
    })),
    ...catalog.removed.videos.map((v): Item => ({ kind: 'video', id: v.video_id, title: v.title })),
  ];

  const removable = (title: string, items: Item[]) =>
    items.length > 0 && (
      <Box component="section" sx={{ mb: 3 }}>
        <Typography variant="h6" component="h2" sx={{ mb: 1 }}>
          {title}
        </Typography>
        <Stack spacing={1}>
          {items.map((item) => (
            <Stack key={item.id} direction="row" spacing={1} sx={{ alignItems: 'center' }}>
              <Typography sx={{ flexGrow: 1 }}>{item.title}</Typography>
              <Button
                size="small"
                color="error"
                disabled={busy}
                aria-label={t('manage.remove_named', { title: item.title })}
                onClick={() => {
                  remove.mutate(item);
                }}
              >
                {t('manage.remove')}
              </Button>
            </Stack>
          ))}
        </Stack>
      </Box>
    );

  return (
    <>
      <Typography color="text.secondary" sx={{ mb: 2 }}>
        {t('manage.hint')}
      </Typography>
      {removable(t('home.channels'), channels)}
      {removable(t('home.approved'), videos)}
      {channels.length + videos.length === 0 && (
        <Typography sx={{ mb: 3 }}>{t('manage.nothing')}</Typography>
      )}
      {removed.length > 0 && (
        <Box component="section" sx={{ mb: 3 }}>
          <Typography variant="h6" component="h2">
            {t('manage.removed')}
          </Typography>
          <Typography variant="body2" color="text.secondary" sx={{ mb: 1 }}>
            {t('manage.removed_hint')}
          </Typography>
          <Stack spacing={1}>
            {removed.map((item) => (
              <Stack
                key={`${item.kind}:${item.id}`}
                direction="row"
                spacing={1}
                sx={{ alignItems: 'center' }}
              >
                <Typography sx={{ flexGrow: 1 }}>
                  {item.title}
                  <Typography component="span" variant="body2" color="text.secondary">
                    {' · '}
                    {t(`manage.kind.${item.kind}`)}
                  </Typography>
                </Typography>
                <Button
                  size="small"
                  disabled={busy}
                  aria-label={t('manage.put_back_named', { title: item.title })}
                  onClick={() => {
                    putBack.mutate(item);
                  }}
                >
                  {t('manage.put_back')}
                </Button>
              </Stack>
            ))}
          </Stack>
        </Box>
      )}
    </>
  );
}
