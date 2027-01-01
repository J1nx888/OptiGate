import Button from '@mui/material/Button';
import Typography from '@mui/material/Typography';
import { useTranslation } from 'react-i18next';
import { Link as RouterLink } from 'react-router';

import type { Blocking, ReachingSchedule } from '@/api/endpoints/users';
import { Hint } from '@/components/SectionCard';
import { formatUntil } from '@/datetime/format';
import { useHouseholdZone } from '@/datetime/useHouseholdZone';
import { ListRow, ListRows } from '@/components/rows/ListRow';
import { useWho } from '@/pages/rules/useWho';
import { scheduleHref } from '@/schedules/links';
import { useScheduleWords } from '@/schedules/useScheduleWords';

/** The schedules that reach a person, group or device: what each does in
 *  words, everyone it is for, and whether it is on now. */
export function ReachingSchedules({
  from,
  blocking,
}: {
  /** `?from=` for the schedules' own pages, e.g. "user:3". */
  from: string;
  blocking: Blocking;
}) {
  const { t } = useTranslation('schedules');
  const words = useScheduleWords(useHouseholdZone());
  const blockedBy = (schedule: ReachingSchedule) =>
    blocking.blocked_categories.flatMap(({ category, schedule_id, note }) => {
      if (!category || schedule_id !== schedule.id) return [];
      return note
        ? [`${category.name} ${t('blocked.note_paren', { note: t(`blocked.notes.${note}`) })}`]
        : [category.name];
    });
  return (
    <ListRows label={t('reach.aria')}>
      {blocking.schedules.map((schedule) => (
        <ListRow
          key={schedule.id}
          actions={
            <Button
              size="small"
              variant="outlined"
              component={RouterLink}
              to={scheduleHref(schedule.id, from)}
              aria-label={t('reach.change_aria', { name: schedule.name })}
            >
              {t('reach.change')}
            </Button>
          }
        >
          {schedule.name}
          <Hint component="div">
            <div>{words(schedule, blockedBy(schedule))}</div>
            <WhoFor schedule={schedule} />
            <OnNow schedule={schedule} />
          </Hint>
        </ListRow>
      ))}
    </ListRows>
  );
}

/** Everyone the schedule is for, since a change on its page changes it for
 *  all of them, and the devices it reaches this one on when only those. */
function WhoFor({ schedule: { targets, via } }: { schedule: ReachingSchedule }) {
  const { t } = useTranslation('schedules');
  const who = useWho();
  if (targets.everyone) return <div>{t('reach.for_everyone')}</div>;
  const names = (refs: { name: string }[]) => refs.map((ref) => ref.name);
  const applies = who({
    is_global: false,
    users: names(targets.users),
    groups: names(targets.groups),
    devices: names(targets.devices),
  });
  const devices = via.flatMap((v) => (v.kind === 'device' ? [v.device_name] : []));
  const others = targets.users.length + targets.groups.length + targets.devices.length;
  const onlyThere = devices.length === via.length && others > devices.length;
  return (
    <div>
      {t('reach.for', { who: applies })}
      {onlyThere && ` ${t('reach.only_on', { devices: devices.join(', ') })}`}
    </div>
  );
}

/** Whether it is on, on which devices when not all, until when, and whether
 *  it was chosen for now. */
function OnNow({ schedule }: { schedule: ReachingSchedule }) {
  const { on_now, on_devices, until, shifted } = schedule;
  const { t } = useTranslation('schedules');
  const zone = useHouseholdZone();
  if (!on_now) return null;
  const wording = on_devices.length > 0 ? 'reach.on_now_devices' : 'reach.on_now';
  const devices = on_devices.join(', ');
  return (
    <Typography variant="body2" color="text.primary" sx={{ fontWeight: 600 }}>
      {until
        ? t(`${wording}_until`, { devices, until: formatUntil(until, zone) })
        : t(wording, { devices })}
      {shifted && ` ${t('reach.for_now')}`}
    </Typography>
  );
}
