import Button from '@mui/material/Button';
import { useTranslation } from 'react-i18next';

import { type YouTubeBlocked, youtubeApi, youtubeKeys } from '@/api/endpoints/youtube';
import { type Column, DataTable } from '@/components/DataTable';
import { ItemLink } from '@/components/ItemLink';
import { Hint, SectionCard } from '@/components/SectionCard';
import { Timestamp } from '@/components/Timestamp';
import { useActionMutation } from '@/hooks/useActionMutation';

/** The household block list: channels and videos nobody can play, find in
 *  a search, ask for or have approved, until unblocked. Things are added
 *  from the "Approve or block" card and the Block buttons on other rows. */
export function BlockedCard({ blocked }: { blocked: YouTubeBlocked[] }) {
  const { t } = useTranslation('integrations');
  const unblock = useActionMutation({
    mutationFn: youtubeApi.unblock,
    invalidate: [youtubeKeys.view],
  });
  const columns: Column<YouTubeBlocked>[] = [
    {
      id: 'what',
      header: t('youtube.blocked.what'),
      cell: (item) => (
        <>
          <ItemLink integration="youtube" kind={item.kind} id={item.target_id}>
            {item.title}
          </ItemLink>
          <Hint component="div">
            {t(`youtube.requests.kind.${item.kind}`)}
            {item.channel_title ? ` · ${item.channel_title}` : ''}
          </Hint>
        </>
      ),
      sortKind: 'text',
      sortValue: (item) => item.title,
    },
    {
      id: 'when',
      header: t('youtube.blocked.when'),
      cell: (item) => <Timestamp value={item.created_at} />,
    },
    {
      id: 'actions',
      header: '',
      cell: (item) => (
        <Button
          size="small"
          disabled={unblock.isPending}
          aria-label={t('youtube.blocked.unblock_named', { title: item.title })}
          onClick={() => {
            unblock.mutate({ kind: item.kind, target_id: item.target_id });
          }}
        >
          {t('youtube.blocked.unblock')}
        </Button>
      ),
    },
  ];
  return (
    <SectionCard title={t('youtube.blocked.title', { count: blocked.length })}>
      <Hint>{t('youtube.blocked.hint')}</Hint>
      <DataTable
        tableId="youtube-blocked"
        ariaLabel={t('youtube.blocked.aria')}
        columns={columns}
        rows={blocked}
        getRowId={(item) => `${item.kind}:${item.target_id}`}
        emptyText={t('youtube.blocked.empty')}
      />
    </SectionCard>
  );
}
