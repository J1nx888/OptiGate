import Button from '@mui/material/Button';
import { useTranslation } from 'react-i18next';

import { type PersonLiveChannel, userKeys } from '@/api/endpoints/users';
import { youtubeApi, youtubeKeys } from '@/api/endpoints/youtube';
import { type Column, DataTable } from '@/components/DataTable';
import { ItemLink } from '@/components/ItemLink';
import { Hint, SectionCard } from '@/components/SectionCard';
import { useActionMutation } from '@/hooks/useActionMutation';

/** A person's YouTube channels and whether their live streams are on for
 *  them (internal #310). On by name can be turned off here; on for everyone or
 *  through a device is changed on the YouTube page. */
export function YouTubeLiveCard({
  userId,
  name,
  channels,
}: {
  userId: number;
  name: string;
  channels: PersonLiveChannel[];
}) {
  const { t } = useTranslation('users');
  const setLive = useActionMutation({
    mutationFn: youtubeApi.setPersonLive,
    invalidate: [userKeys.detail(userId), youtubeKeys.view],
  });

  const columns: Column<PersonLiveChannel>[] = [
    {
      id: 'title',
      header: t('youtube_live.channel'),
      cell: (c) => (
        <ItemLink integration="youtube" kind="channel" id={c.channel_id}>
          {c.title}
        </ItemLink>
      ),
      sortKind: 'text',
      sortValue: (c) => c.title,
    },
    {
      id: 'live',
      header: t('youtube_live.status'),
      cell: (c) => t(`youtube_live.why.${c.live ?? 'off'}`, { name }),
    },
    {
      id: 'actions',
      header: '',
      cell: (c) =>
        c.live === null || c.live === 'person' ? (
          <Button
            size="small"
            disabled={setLive.isPending}
            onClick={() => {
              setLive.mutate({ userId, id: c.channel_id, on: c.live === null });
            }}
          >
            {c.live === null
              ? t('youtube_live.turn_on', { name })
              : t('youtube_live.turn_off', { name })}
          </Button>
        ) : (
          <Hint component="span">{t('youtube_live.elsewhere')}</Hint>
        ),
    },
  ];

  return (
    <SectionCard title={t('youtube_live.title')}>
      <Hint>{t('youtube_live.hint', { name })}</Hint>
      <DataTable
        tableId="userYouTubeLive"
        rows={channels}
        columns={columns}
        getRowId={(c) => c.channel_id}
        emptyText={t('youtube_live.empty', { name })}
        ariaLabel={t('youtube_live.title')}
      />
    </SectionCard>
  );
}
