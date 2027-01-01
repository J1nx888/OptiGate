import Box from '@mui/material/Box';
import Button from '@mui/material/Button';
import Stack from '@mui/material/Stack';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Link as RouterLink } from 'react-router';

import { type DeviceRow, type GroupDetail, groupsApi } from '@/api/endpoints/devices';
import { EntityPicker } from '@/components/EntityPicker';
import { Hint } from '@/components/SectionCard';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useConfirm } from '@/hooks/useConfirm';
import { ListRow, ListRows } from '@/components/rows/ListRow';
import { RuleListCard } from '@/pages/rules/RuleListCard';
import { withFrom } from '@/schedules/links';

import { NameWithChip } from './NameWithChip';
import { DEVICE_INVALIDATE } from './shared';
import { deviceException } from './status';
import { useDeviceName } from './useDeviceName';
import { useSeen } from './useSeen';

/** The devices in a group. */
export function GroupDevicesCard({ data, asOf }: { data: GroupDetail; asOf: number }) {
  const { t } = useTranslation('devices');
  return (
    <RuleListCard
      title={t('group.devices')}
      addLabel={t('group.add_devices')}
      addForm={(close) => <AddDevicesForm data={data} onAdded={close} />}
    >
      {data.members.length ? (
        <ListRows label={t('group.devices_aria')}>
          {data.members.map((member) => (
            <Member key={member.id} group={data.group} member={member} asOf={asOf} />
          ))}
        </ListRows>
      ) : (
        <Hint>{t('list.empty')}</Hint>
      )}
    </RuleListCard>
  );
}

function Member({
  group,
  member,
  asOf,
}: {
  group: GroupDetail['group'];
  member: DeviceRow;
  asOf: number;
}) {
  const { t } = useTranslation(['devices', 'common']);
  const confirm = useConfirm();
  const name = useDeviceName()(member);
  const seen = useSeen(asOf);
  const remove = useActionMutation({
    mutationFn: groupsApi.removeDevice,
    invalidate: DEVICE_INVALIDATE,
  });
  const askRemove = async () => {
    // It may have to sign in only when the group is what lets it online.
    const letOnline = group.bypass_login && !member.bypass_login;
    const ok = await confirm({
      body: t(letOnline ? 'group.remove_confirm_sign_in' : 'group.remove_confirm', {
        device: name,
        group: group.name,
      }),
      confirmLabel: t('common:actions.remove'),
    });
    if (ok) remove.mutate({ id: group.id, device_id: member.id });
  };
  return (
    <ListRow
      hint={seen(member)}
      actions={
        <>
          <Button
            size="small"
            color="error"
            aria-label={t('group.remove_aria', { name })}
            disabled={remove.isPending}
            onClick={() => void askRemove()}
          >
            {t('common:actions.remove')}
          </Button>
          <Button
            size="small"
            component={RouterLink}
            to={withFrom(`/devices/${String(member.id)}`, `group:${String(group.id)}`)}
            aria-label={t('list.open_aria', { name })}
          >
            {t('list.open')}
          </Button>
        </>
      }
    >
      {/* The top of the page says it when the whole group isn't filtered. */}
      <NameWithChip exception={group.ignored ? null : deviceException(member)}>
        <span>{name}</span>
      </NameWithChip>
    </ListRow>
  );
}

function AddDevicesForm({ data, onAdded }: { data: GroupDetail; onAdded: () => void }) {
  const { t } = useTranslation('devices');
  const { id, name } = data.group;
  const [picked, setPicked] = useState<number[]>([]);
  const add = useActionMutation({
    mutationFn: groupsApi.addDevices,
    invalidate: DEVICE_INVALIDATE,
    onSuccess: onAdded,
  });
  return (
    <Stack
      component="form"
      spacing={1}
      noValidate
      aria-label={t('group.add_devices')}
      sx={{ pt: 1 }}
      onSubmit={(e) => {
        e.preventDefault();
        add.mutate({ id, device_ids: picked });
      }}
    >
      <Hint>{t('group.add_hint', { name })}</Hint>
      <EntityPicker<number>
        multiple
        label={t('group.add_label')}
        emptyText={t('group.add_empty')}
        options={data.addable_devices}
        value={picked}
        onChange={setPicked}
      />
      <Box>
        <Button type="submit" variant="contained" disabled={add.isPending || !picked.length}>
          {t('group.add', { name })}
        </Button>
      </Box>
    </Stack>
  );
}
