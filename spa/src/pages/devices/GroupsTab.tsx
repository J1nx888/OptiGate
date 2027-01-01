import Button from '@mui/material/Button';
import Stack from '@mui/material/Stack';
import { useForm } from 'react-hook-form';
import { useTranslation } from 'react-i18next';
import { Link as RouterLink } from 'react-router';

import { groupsApi, type ListedGroup } from '@/api/endpoints/devices';
import { RhfTextField } from '@/components/form/RhfTextField';
import { Hint } from '@/components/SectionCard';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useServerFieldErrors } from '@/hooks/useServerFieldErrors';
import { ListRow, ListRows } from '@/components/rows/ListRow';
import { RuleListCard } from '@/pages/rules/RuleListCard';

import { GroupPauseButton } from './GroupPauseButton';
import { NameWithChip } from './NameWithChip';
import { sentences } from './sentences';
import { DEVICE_INVALIDATE } from './shared';
import { groupException, groupIsPausable } from './status';

/** Devices several people share, with rules of their own: TVs, consoles. */
export function GroupsTab({ groups }: { groups: ListedGroup[] }) {
  const { t } = useTranslation('devices');
  return (
    <RuleListCard
      title={t('groups.title')}
      addLabel={t('groups.add')}
      addForm={(close) => <AddGroupForm onAdded={close} />}
    >
      <Hint>{t('groups.hint')}</Hint>
      {groups.length > 0 ? (
        <ListRows label={t('groups.title')}>
          {groups.map((group) => (
            <Group key={group.id} group={group} />
          ))}
        </ListRows>
      ) : (
        <Hint>{t('groups.empty')}</Hint>
      )}
    </RuleListCard>
  );
}

function Group({ group }: { group: ListedGroup }) {
  const { t } = useTranslation('devices');
  const { id, name, ignored, pause } = group;
  return (
    <ListRow
      hint={sentences([
        t('groups.devices', { count: group.device_count }),
        group.bypass_login && !ignored && t('groups.no_sign_in'),
        group.site_count > 0 && t('groups.sites', { count: group.site_count }),
        pause.by === null &&
          pause.paused_count > 0 &&
          t('groups.some_paused', { count: pause.paused_count }),
      ])}
      actions={
        <>
          {groupIsPausable(group, pause) && <GroupPauseButton id={id} name={name} pause={pause} />}
          <Button
            size="small"
            component={RouterLink}
            to={`/groups/${String(id)}`}
            aria-label={t('list.open_aria', { name })}
          >
            {t('list.open')}
          </Button>
        </>
      }
    >
      <NameWithChip exception={groupException(group, pause)}>
        <span>{name}</span>
      </NameWithChip>
    </ListRow>
  );
}

function AddGroupForm({ onAdded }: { onAdded: () => void }) {
  const { t } = useTranslation('devices');
  const form = useForm<{ name: string }>({ defaultValues: { name: '' } });
  const fieldErrors = useServerFieldErrors(form.setError, ['name']);
  const add = useActionMutation({
    mutationFn: groupsApi.create,
    invalidate: DEVICE_INVALIDATE,
    onSuccess: onAdded,
    onError: fieldErrors,
  });
  return (
    <Stack
      component="form"
      direction={{ xs: 'column', sm: 'row' }}
      spacing={1}
      noValidate
      aria-label={t('groups.add')}
      sx={{ pt: 1 }}
      onSubmit={(e) =>
        void form.handleSubmit(({ name }) => {
          add.mutate(name);
        })(e)
      }
    >
      <RhfTextField
        control={form.control}
        name="name"
        size="small"
        label={t('groups.add_label')}
        placeholder={t('groups.add_placeholder')}
        rules={{ required: t('required') }}
      />
      <Button type="submit" variant="contained" disabled={add.isPending}>
        {t('groups.add')}
      </Button>
    </Stack>
  );
}
