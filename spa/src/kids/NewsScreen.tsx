import Alert from '@mui/material/Alert';
import Box from '@mui/material/Box';
import Button from '@mui/material/Button';
import Chip from '@mui/material/Chip';
import Link from '@mui/material/Link';
import Skeleton from '@mui/material/Skeleton';
import Stack from '@mui/material/Stack';
import Typography from '@mui/material/Typography';
import { visuallyHidden } from '@mui/utils';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { useEffect, useMemo, useRef } from 'react';
import { useTranslation } from 'react-i18next';

import { formatTimestamp } from '@/datetime/format';

import { approvedKey, kidsActions, kidsKeys, type NewsItem, useNewsQuery } from './api';
import { ApprovedSections } from './ApprovedSections';
import { EXTERNAL_REL } from './external';
import { ItemPicture } from './ItemPicture';

const WIDE_PICTURE = { width: 72, height: 40 };

/**
 * "My Content", starting with New (internal #224): what a parent newly approved, newest first.
 * Opening it counts as seeing it: the badges clear, while the entries
 * that were new keep their "New" mark until the screen is opened again.
 * Below it, everything that is approved (internal #226), with the same marks.
 */
export function NewsScreen({ zone }: { zone: string }) {
  const { t } = useTranslation('kids');
  const queryClient = useQueryClient();
  const news = useNewsQuery();
  // The unseen items last marked seen: news that arrives while the screen
  // stays open is marked too, not only the first batch (internal #463).
  const markedSeen = useRef('');

  const seen = useMutation({
    mutationFn: kidsActions.newsSeen,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: kidsKeys.home }),
  });

  const clear = useMutation({
    mutationFn: kidsActions.newsClear,
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: kidsKeys.news });
      await queryClient.invalidateQueries({ queryKey: kidsKeys.home });
    },
  });

  const { mutate: markSeen } = seen;
  const newKeys = useMemo(
    () =>
      new Set(
        (news.data ?? [])
          .filter((item) => !item.seen)
          .map((item) => approvedKey(item.integration, item.kind, item.target_id)),
      ),
    [news.data],
  );

  const unseen = [...newKeys].sort().join(' ');

  useEffect(() => {
    if (!unseen || markedSeen.current === unseen) return;

    markedSeen.current = unseen;
    markSeen();
  }, [unseen, markSeen]);

  return (
    <>
      <Typography component="h1" sx={visuallyHidden}>
        {t('news.screen_title')}
      </Typography>
      <Typography variant="h6" component="h2">
        {t('news.title')}
      </Typography>
      <Typography color="text.secondary" sx={{ mb: 2 }}>
        {t('news.intro')}
      </Typography>
      {news.isPending ? (
        <Skeleton variant="rounded" height={120} />
      ) : news.isError ? (
        <Alert severity="error">{t('errors.unreachable')}</Alert>
      ) : news.data.length === 0 ? (
        <Typography color="text.secondary">{t('news.empty')}</Typography>
      ) : (
        <>
          <Stack component="ul" spacing={0} sx={{ listStyle: 'none', p: 0, m: 0 }}>
            {news.data.map((item) => (
              <NewsRow key={item.id} item={item} zone={zone} />
            ))}
          </Stack>
          <Box sx={{ textAlign: 'right', mt: 1 }}>
            <Button
              loading={clear.isPending}
              onClick={() => {
                clear.mutate();
              }}
            >
              {t('news.clear')}
            </Button>
          </Box>
        </>
      )}
      <ApprovedSections newKeys={newKeys} />
    </>
  );
}

function NewsRow({ item, zone }: { item: NewsItem; zone: string }) {
  const { t } = useTranslation('kids');
  const sentence = t(`news.item.${item.kind}`, {
    title: item.title,
    defaultValue: t('news.item.other', { title: item.title }),
  });

  const text = (
    <Box sx={{ flex: 1, minWidth: 0 }}>
      <Typography sx={{ overflowWrap: 'anywhere' }}>{sentence}</Typography>
      <Typography variant="body2" color="text.secondary">
        {item.service} · {formatTimestamp(item.created_at, zone)}
      </Typography>
      {item.note && (
        <Typography variant="body2" sx={{ fontStyle: 'italic' }}>
          {t('news.note', { note: item.note })}
        </Typography>
      )}
    </Box>
  );

  return (
    <Box
      component="li"
      sx={{
        display: 'flex',
        gap: 1.5,
        alignItems: 'center',
        py: 1.5,
        borderTop: 1,
        borderColor: 'divider',
      }}
    >
      <ItemPicture kind={item.kind} url={item.thumbnail_url} wide={WIDE_PICTURE} />
      {item.link ? (
        <Link
          href={item.link}
          underline="none"
          color="inherit"
          rel={item.external ? EXTERNAL_REL : undefined}
          target={item.external ? '_blank' : undefined}
          sx={{ flex: 1, minWidth: 0, display: 'flex' }}
        >
          {text}
        </Link>
      ) : (
        text
      )}
      {!item.seen && <Chip size="small" color="primary" variant="outlined" label={t('news.new')} />}
    </Box>
  );
}
