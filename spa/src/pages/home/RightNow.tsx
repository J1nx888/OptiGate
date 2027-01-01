import Typography from '@mui/material/Typography';
import { useTranslation } from 'react-i18next';

import type { ChildNow, ScheduleNow } from '@/api/endpoints/home';
import type { Pause, SharedPause } from '@/api/endpoints/pause';
import type { ChildToday } from '@/api/endpoints/users';
import { Hint } from '@/components/SectionCard';
import { formatUntil } from '@/datetime/format';
import { useHouseholdZone } from '@/datetime/useHouseholdZone';

import { PauseNote } from './PauseNote';

interface RightNowProps {
  child: { pause: Pause | SharedPause | null; schedules: ChildNow['schedules'] };
  then?: ChildToday['then'];
  /** Whose device it is, on a device's page. */
  owner?: string | null;
}

/** The one thing that says most about a child, a device or a group now: a
 *  pause, else the schedule in effect and when it ends. */
export function RightNow({ child: { pause, schedules }, then, owner }: RightNowProps) {
  if (pause?.by) return <PauseNote pause={pause} owner={owner} />;
  return (
    <>
      {pause && <SomePaused pause={pause} />}
      <OnNow schedules={schedules} then={then} />
    </>
  );
}

function SomePaused({
  pause: { paused_count: count, device_count: total },
}: {
  pause: SharedPause;
}) {
  const { t } = useTranslation('home');
  if (count === 0) return null;
  return <Typography variant="body2">{t('children.some_paused', { count, total })}</Typography>;
}

/** All of them in one line, then one for each device that has its own. */
function OnNow({ schedules, then }: Pick<ChildNow, 'schedules'> & Pick<RightNowProps, 'then'>) {
  const { t } = useTranslation('home');
  if (schedules.length === 0) return <Hint>{t('children.nothing_on')}</Hint>;
  const [, ...rest] = schedules;
  const others = rest.filter(({ device }) => !device);
  const lines = schedules.filter(({ device }, index) => index === 0 || device);
  return (
    <>
      {lines.map((schedule, index) => (
        <Typography key={`${String(schedule.id)}-${String(schedule.device?.id)}`} variant="body2">
          <Until schedule={schedule} />
          {index === 0 && then && t('children.then', { name: then.name })}
          {index === 0 &&
            others.length > 0 &&
            ` ${t('children.also', { names: others.map((s) => s.name).join(', ') })}`}
        </Typography>
      ))}
    </>
  );
}

/** A schedule by name, and when it ends; one on a single device names it. */
function Until({
  schedule: { name, until, device, lockout_all: lockout },
}: {
  schedule: ScheduleNow;
}) {
  const { t } = useTranslation('home');
  const zone = useHouseholdZone();
  const wording = device ? 'children.device_on' : lockout ? 'children.off' : 'children.on';
  const values = { name, device: device?.name };
  return until
    ? t(`${wording}_until`, { ...values, until: formatUntil(until, zone) })
    : t(wording, values);
}
