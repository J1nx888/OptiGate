import Button from '@mui/material/Button';
import MenuItem from '@mui/material/MenuItem';
import Stack from '@mui/material/Stack';
import TextField from '@mui/material/TextField';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';

import { devicesApi, type GroupRow } from '@/api/endpoints/devices';
import { BulkToolbar } from '@/components/BulkToolbar';
import { Hint } from '@/components/SectionCard';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useConfirm } from '@/hooks/useConfirm';
import { DialogButton } from '@/pages/users/DialogButton';

import { DEVICE_INVALIDATE } from './shared';

/** What can be done to every ticked device at once. */
export function BulkActions({
  ids,
  groups,
  onDone,
  children,
}: {
  ids: number[];
  groups: GroupRow[];
  onDone: () => void;
  /** The tick for all of them. */
  children: React.ReactNode;
}) {
  const { t } = useTranslation(['devices', 'home', 'common']);
  const confirm = useConfirm();
  const options = { invalidate: DEVICE_INVALIDATE, onSuccess: onDone };
  const pause = useActionMutation({ mutationFn: devicesApi.bulkPause, ...options });
  const resume = useActionMutation({ mutationFn: devicesApi.bulkResume, ...options });
  const remove = useActionMutation({ mutationFn: devicesApi.bulkDelete, ...options });
  const ignore = useActionMutation({ mutationFn: devicesApi.bulkIgnore, ...options });
  const none = ids.length === 0;

  const askIgnore = async () => {
    const ok = await confirm({
      body: t('bulk.confirm_not_filtered'),
      confirmLabel: t('bulk.not_filtered'),
    });
    if (ok) ignore.mutate({ ids, ignored: true });
  };
  const askRemove = async () => {
    const ok = await confirm({
      body: t('bulk.confirm_delete'),
      confirmLabel: t('common:actions.delete'),
    });
    if (ok) remove.mutate(ids);
  };

  return (
    <BulkToolbar leading={children} countText={t('bulk.selected', { count: ids.length })}>
      <Button
        size="small"
        disabled={none || pause.isPending}
        onClick={() => {
          pause.mutate(ids);
        }}
      >
        {t('home:children.pause')}
      </Button>
      <Button
        size="small"
        disabled={none || resume.isPending}
        onClick={() => {
          resume.mutate(ids);
        }}
      >
        {t('home:children.resume')}
      </Button>
      <Button size="small" disabled={none || ignore.isPending} onClick={() => void askIgnore()}>
        {t('bulk.not_filtered')}
      </Button>
      <Button
        size="small"
        title={t('bulk.filter_again_title')}
        disabled={none || ignore.isPending}
        onClick={() => {
          ignore.mutate({ ids, ignored: false });
        }}
      >
        {t('bulk.filter_again')}
      </Button>
      {!none && (
        <DialogButton label={t('bulk.put_in_group')}>
          <PutInGroup ids={ids} groups={groups} onDone={onDone} />
        </DialogButton>
      )}
      <Button
        size="small"
        color="error"
        disabled={none || remove.isPending}
        onClick={() => void askRemove()}
      >
        {t('common:actions.delete')}
      </Button>
    </BulkToolbar>
  );
}

/** Its dialog goes with the ticks once it worked. */
function PutInGroup({
  ids,
  groups,
  onDone,
}: {
  ids: number[];
  groups: GroupRow[];
  onDone: () => void;
}) {
  const { t } = useTranslation('devices');
  const [groupId, setGroupId] = useState<number | null>(null);
  const assign = useActionMutation({
    mutationFn: devicesApi.bulkAssignGroup,
    invalidate: DEVICE_INVALIDATE,
    onSuccess: onDone,
  });
  if (groups.length === 0) return <Hint>{t('bulk.no_groups')}</Hint>;
  return (
    <Stack spacing={2} sx={{ alignItems: 'flex-start', pt: 1 }}>
      <Hint>{t('bulk.group_hint')}</Hint>
      <TextField
        select
        size="small"
        label={t('bulk.group')}
        value={groupId ?? ''}
        onChange={(e) => {
          setGroupId(Number(e.target.value));
        }}
        sx={{ minWidth: 240 }}
      >
        {groups.map((group) => (
          <MenuItem key={group.id} value={group.id}>
            {group.name}
          </MenuItem>
        ))}
      </TextField>
      <Button
        variant="contained"
        disabled={groupId === null || assign.isPending}
        onClick={() => {
          if (groupId !== null) assign.mutate({ ids, group_id: groupId });
        }}
      >
        {t('bulk.put')}
      </Button>
    </Stack>
  );
}
