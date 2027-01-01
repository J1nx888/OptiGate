import Button from '@mui/material/Button';
import Stack from '@mui/material/Stack';
import { useTranslation } from 'react-i18next';
import { Link as RouterLink } from 'react-router';

import type { ListedChild } from '@/api/endpoints/users';
import { StatusChip } from '@/components/badges';
import { BedtimeOff } from '@/pages/home/BedtimeOff';
import { PauseButton } from '@/pages/home/PauseButton';
import { RightNow } from '@/pages/home/RightNow';
import { ListRow, ListRows } from '@/components/rows/ListRow';

import { useWaitingFor } from './useWaitingFor';

/** The children, one row each: what is on for them now, and what waits. */
export function ChildRows({ people }: { people: ListedChild[] }) {
  const { t } = useTranslation('nav');
  return (
    <ListRows label={t('users')}>
      {people.map((child) => (
        <Row key={child.id} child={child} />
      ))}
    </ListRows>
  );
}

function Row({ child }: { child: ListedChild }) {
  const { t } = useTranslation(['users', 'home']);
  const { id, name, pause, device_count: count, online_count: online } = child;
  const { count: waiting } = useWaitingFor(id);
  const devices = t('list.devices', { count });
  return (
    <ListRow
      hint={online > 0 ? t('list.some_online', { devices, count: online }) : devices}
      actions={
        <>
          <PauseButton child={child} />
          <Button
            size="small"
            component={RouterLink}
            to={`/users/${String(id)}`}
            aria-label={t('devices.open_aria', { name })}
          >
            {t('devices.open')}
          </Button>
        </>
      }
    >
      <Stack direction="row" useFlexGap sx={{ gap: 1, alignItems: 'center', flexWrap: 'wrap' }}>
        <span>{name}</span>
        {pause.by && <StatusChip tone="blocked" label={t('home:children.paused')} />}
        {waiting > 0 && <StatusChip tone="pending" label={t('list.waiting', { count: waiting })} />}
      </Stack>
      <RightNow child={child} />
      <BedtimeOff phones={child.phones_screen_time_off} />
    </ListRow>
  );
}
