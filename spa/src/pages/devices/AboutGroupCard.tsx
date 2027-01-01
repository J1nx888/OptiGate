import Button from '@mui/material/Button';
import Stack from '@mui/material/Stack';
import { useTranslation } from 'react-i18next';

import { type GroupRow, groupsApi } from '@/api/endpoints/devices';
import { Hint, SectionCard } from '@/components/SectionCard';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useConfirm } from '@/hooks/useConfirm';
import { ListRows } from '@/components/rows/ListRow';
import { ChangeRow } from '@/components/rows/ChangeRow';
import { DeleteRow } from '@/components/rows/DeleteRow';

import { DEVICE_INVALIDATE } from './shared';
import { useDeleteGroup } from './useDeleteGroup';
import { SwitchRow } from '@/components/rows/SwitchRow';

/** A group's settings, for every device in it. Each device's own setting
 *  stays as it is underneath. */
export function AboutGroupCard({ group }: { group: GroupRow }) {
  const { t } = useTranslation('devices');
  return (
    <SectionCard title={t('group.about_title')}>
      <ListRows label={t('group.about_title')}>
        <SigningIn group={group} />
        <Filtering group={group} />
        <DeleteRow deletion={useDeleteGroup(group)} />
      </ListRows>
    </SectionCard>
  );
}

function SigningIn({ group }: { group: GroupRow }) {
  const { t } = useTranslation('devices');
  const { id, name, bypass_login: on, ignored } = group;
  const set = useActionMutation({
    mutationFn: groupsApi.setBypassLogin,
    invalidate: DEVICE_INVALIDATE,
  });
  return (
    <SwitchRow
      title={t('signing.title')}
      state={t(on ? 'group.signing_none' : 'group.signing_own')}
      label={t('signing.label')}
      on={on}
      busy={set.isPending}
      onSwitch={(enabled) => {
        set.mutate({ id, enabled });
      }}
    >
      {t('group.signing_hint', { name })}
      {ignored && ` ${t('group.signing_not_filtered')}`}
    </SwitchRow>
  );
}

function Filtering({ group }: { group: GroupRow }) {
  const { t } = useTranslation('devices');
  const confirm = useConfirm();
  const { id, name, ignored } = group;
  const set = useActionMutation({
    mutationFn: groupsApi.setIgnored,
    invalidate: DEVICE_INVALIDATE,
  });
  const stop = async () => {
    const ok = await confirm({
      body: t('group.filtering_confirm', { name }),
      confirmLabel: t('group.filtering_stop'),
    });
    if (ok) set.mutate({ id, enabled: true });
  };
  return (
    <ChangeRow
      title={t('filtering.title')}
      state={t(ignored ? 'exception.not_filtered' : 'filtering.on')}
    >
      <Stack spacing={1} sx={{ alignItems: 'flex-start' }}>
        <Hint>{t('group.filtering_hint')}</Hint>
        {ignored ? (
          <Button
            variant="contained"
            size="small"
            disabled={set.isPending}
            onClick={() => {
              set.mutate({ id, enabled: false });
            }}
          >
            {t('group.filtering_again')}
          </Button>
        ) : (
          <Button
            variant="outlined"
            color="error"
            size="small"
            disabled={set.isPending}
            onClick={() => void stop()}
          >
            {t('group.filtering_stop')}
          </Button>
        )}
      </Stack>
    </ChangeRow>
  );
}
