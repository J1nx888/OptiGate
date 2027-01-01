import Button from '@mui/material/Button';
import Stack from '@mui/material/Stack';
import { useTranslation } from 'react-i18next';

import type { DeviceDetail } from '@/api/endpoints/devices';
import { Hint } from '@/components/SectionCard';
import { ChangeRow } from '@/components/rows/ChangeRow';
import { useStateWhile } from '@/hooks/useStateWhile';

import { AssignmentPicker } from './AssignmentPicker';
import { useDeviceUpdate } from './useDeviceUpdate';

const NO_ONE = '';

/** Whose the device is, and so whose rules apply to it. */
export function WhoseRow({ data }: { data: DeviceDetail }) {
  const { t } = useTranslation(['devices', 'common']);
  const { busy, save } = useDeviceUpdate(data);
  const { assignment: owner, ignored, pending, needs_owner: needsOwner } = data.device;
  const waiting = pending && owner.kind === 'none';
  const [whose, setWhose] = useStateWhile(
    `${data.assignment} ${String(waiting)} ${String(needsOwner)}`,
    ignored || waiting || needsOwner ? null : data.assignment,
  );

  const onSave = () => {
    if (whose === null) return;
    // A device that waits gets no internet from belonging to no one alone;
    // one that is signed in keeps its own setting.
    save(
      whose === NO_ONE && pending
        ? { assignment: whose, bypass_login: true }
        : { assignment: whose },
    );
  };

  return (
    <ChangeRow
      title={t('about.whose')}
      state={t(`about.whose_is.${waiting ? 'waiting' : owner.kind}`, { name: owner.label ?? '' })}
    >
      <Stack spacing={1} sx={{ alignItems: 'flex-start', pt: 1 }}>
        {ignored && <Hint>{t('about.whose_filters')}</Hint>}
        <Stack direction="row" useFlexGap sx={{ flexWrap: 'wrap', gap: 1 }}>
          <AssignmentPicker
            options={data.assignment_options.filter((option) => option.kind !== 'ignored')}
            value={whose}
            onChange={setWhose}
          />
          <Button
            variant="contained"
            sx={{ alignSelf: 'flex-start' }}
            disabled={busy || whose === null}
            onClick={onSave}
          >
            {t('common:actions.save')}
          </Button>
        </Stack>
      </Stack>
    </ChangeRow>
  );
}
