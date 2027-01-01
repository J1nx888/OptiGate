import Alert from '@mui/material/Alert';
import Button from '@mui/material/Button';
import Link from '@mui/material/Link';
import Stack from '@mui/material/Stack';
import { useState } from 'react';

import { StatusChip } from '@/components/badges';
import { type Column, DataTable } from '@/components/DataTable';
import { Hint } from '@/components/SectionCard';
import { Timestamp } from '@/components/Timestamp';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useConfirm } from '@/hooks/useConfirm';
import { formatDuration } from '@/watch/format';

import { type TwitchBroadcast, twitchApi, twitchKeys, type TwitchLabel } from './api';
import { labelNames } from './labels';
import { useTwitchText } from './text';
import { blockedCategories, useConfirmBlockedCategories } from './useConfirmBlockedCategories';

/** The blocked categories its stream showed. */
const blockedOf = (b: TwitchBroadcast) => b.categories.filter((c) => c.blocked);

/** Past broadcasts with a checkbox each (and Select all in the header),
 *  Approve selected and, where approved ones are listed, Remove approval.
 *  Approving any that showed a blocked category asks first, naming them
 *  (design "Blocked-category warning"). No pictures: the dashboard
 *  loads no images from Twitch; the title opens the broadcast there. */
export function BroadcastTable({
  tableId,
  rows,
  labels,
  showChannel = false,
  canRemove = false,
  emptyText,
}: {
  tableId: string;
  rows: TwitchBroadcast[];
  labels: TwitchLabel[];
  showChannel?: boolean;
  canRemove?: boolean;
  emptyText: string;
}) {
  const t = useTwitchText();
  const confirm = useConfirm();
  const confirmBlocked = useConfirmBlockedCategories();
  const [selected, setSelected] = useState<ReadonlySet<string | number>>(new Set());
  // A channel's row says how many are approved.
  const invalidate = [twitchKeys.view];
  const clear = () => {
    setSelected(new Set());
  };
  const approve = useActionMutation({
    mutationFn: twitchApi.approveBroadcasts,
    invalidate,
    onSuccess: clear,
  });
  const remove = useActionMutation({
    mutationFn: twitchApi.removeBroadcastApprovals,
    invalidate,
    onSuccess: clear,
  });
  // Only what is still listed counts (a refresh can drop a ticked one).
  const ticked = rows.filter((b) => selected.has(b.video_id));
  const busy = approve.isPending || remove.isPending;

  const onApprove = async () => {
    if (!(await confirmBlocked(ticked))) return;
    approve.mutate({
      video_ids: ticked.map((b) => b.video_id),
      confirm_blocked: ticked.some((b) => blockedCategories(b).length > 0),
    });
  };
  const onRemove = async () => {
    const approved = ticked.filter((b) => b.approved);
    if (
      await confirm({
        body: t('broadcasts.confirm_unapprove', { count: approved.length }),
        confirmLabel: t('broadcasts.unapprove'),
      })
    ) {
      remove.mutate(approved.map((b) => b.video_id));
    }
  };

  const columns: Column<TwitchBroadcast>[] = [
    {
      id: 'title',
      header: t('broadcasts.title'),
      cell: (b) => (
        <Stack spacing={0.5} sx={{ alignItems: 'flex-start' }}>
          <Link href={b.url} target="_blank" rel="noopener noreferrer">
            {b.title}
          </Link>
          {b.description && (
            <Hint
              component="div"
              sx={{
                whiteSpace: 'pre-line',
                overflowWrap: 'anywhere',
                display: '-webkit-box',
                WebkitLineClamp: 2,
                WebkitBoxOrient: 'vertical',
                overflow: 'hidden',
              }}
              title={b.description}
            >
              {b.description}
            </Hint>
          )}
          {blockedOf(b).map((c) => (
            <Alert key={c.id} severity="warning" sx={{ py: 0 }}>
              {t('broadcasts.blocked_category', { name: c.name })}
            </Alert>
          ))}
          {b.category_known ? (
            <Hint component="div">
              {t('broadcasts.categories', {
                categories: b.categories.map((c) => c.name).join(', '),
              })}
            </Hint>
          ) : (
            <Hint component="div">{t('broadcasts.category_unknown')}</Hint>
          )}
          {b.labels.length > 0 && (
            <Hint component="div">
              {t('broadcasts.labels', { labels: labelNames(b.labels, labels) })}
            </Hint>
          )}
          {b.wont_play && (
            <Alert severity="info" icon={false} sx={{ py: 0 }}>
              {t('broadcasts.wont_play')}
            </Alert>
          )}
        </Stack>
      ),
      sortKind: 'text',
      sortValue: (b) => b.title,
      filterValue: (b) => `${b.title} ${b.channel_title}`,
    },
    ...(showChannel
      ? [
          {
            id: 'channel',
            header: t('broadcasts.channel'),
            cell: (b: TwitchBroadcast) => b.channel_title,
            sortKind: 'text' as const,
            sortValue: (b: TwitchBroadcast) => b.channel_title,
          },
        ]
      : []),
    {
      id: 'date',
      header: t('broadcasts.date'),
      cell: (b) => <Timestamp value={b.created_at} />,
      sortKind: 'date',
      sortValue: (b) => b.created_at,
      nowrap: true,
    },
    {
      id: 'length',
      header: t('broadcasts.length'),
      cell: (b) => formatDuration(b.duration_s) ?? '',
      sortKind: 'num',
      sortValue: (b) => b.duration_s,
      align: 'right',
    },
    {
      id: 'status',
      header: t('broadcasts.status'),
      cell: (b) =>
        b.approved ? (
          <StatusChip tone="allowed" label={t('broadcasts.approved')} />
        ) : (
          <Hint component="span">{t('broadcasts.not_approved')}</Hint>
        ),
    },
  ];

  return (
    <>
      <Stack direction="row" spacing={1} sx={{ alignItems: 'center', flexWrap: 'wrap', rowGap: 1 }}>
        <Button
          variant="contained"
          disabled={ticked.length === 0 || busy}
          onClick={() => void onApprove()}
        >
          {t('broadcasts.approve')}
        </Button>
        {canRemove && (
          <Button
            color="error"
            disabled={!ticked.some((b) => b.approved) || busy}
            onClick={() => void onRemove()}
          >
            {t('broadcasts.unapprove')}
          </Button>
        )}
        {ticked.length > 0 && (
          <Hint component="span">{t('broadcasts.selected', { count: ticked.length })}</Hint>
        )}
      </Stack>
      <DataTable
        tableId={tableId}
        ariaLabel={t('broadcasts.aria')}
        columns={columns}
        rows={rows}
        getRowId={(b) => b.video_id}
        emptyText={emptyText}
        selectable
        selected={selected}
        onSelectedChange={setSelected}
      />
    </>
  );
}
