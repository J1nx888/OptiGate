import Stack from '@mui/material/Stack';
import { Trans, useTranslation } from 'react-i18next';

import type { ScheduleRow, ScheduleWindow } from '@/api/endpoints/users';
import { AppLink } from '@/components/AppLink';
import { StatusChip } from '@/components/badges';
import { Hint } from '@/components/SectionCard';
import { Timestamp } from '@/components/Timestamp';

import { scheduleHref } from './links';
import { windowLabel } from './windowLabel';

/** A schedule's name, linked, with its full-lockout and fallback flags. */
export function ScheduleName({
  schedule,
  from,
}: {
  schedule: Pick<ScheduleRow, 'id' | 'name' | 'lockout_all' | 'is_fallback'>;
  from?: string;
}) {
  return (
    <Stack direction="row" spacing={1} useFlexGap sx={{ alignItems: 'center', flexWrap: 'wrap' }}>
      <AppLink to={scheduleHref(schedule.id, from)}>{schedule.name}</AppLink>
      <ScheduleFlags schedule={schedule} />
    </Stack>
  );
}

/** "full lockout" (blocks all internet, categories unused) and "fallback". */
export function ScheduleFlags({
  schedule,
}: {
  schedule: Pick<ScheduleRow, 'lockout_all' | 'is_fallback'>;
}) {
  const { t } = useTranslation('schedules');
  return (
    <>
      {schedule.lockout_all && (
        <StatusChip tone="blocked" label={t('full_lockout')} title={t('row.lockout_title')} />
      )}
      {schedule.is_fallback && (
        <StatusChip tone="pending" label={t('fallback')} title={t('fallback_title')} />
      )}
    </>
  );
}

/** Each window on its own line ("Mon–Fri 9:00 PM–6:00 AM"), then the zone. */
export function ScheduleWhen({ windows, zone }: { windows: ScheduleWindow[]; zone: string }) {
  const { t } = useTranslation('schedules');
  return (
    <>
      {windows.map((w) => (
        <div key={`${w.days.join(',')}-${w.start_time}-${w.end_time}`}>
          {windowLabel(w, t('every_day'), t('all_day'))}
        </div>
      ))}
      <Hint component="span">{zone}</Hint>
    </>
  );
}

/** Who a schedule is set for: "Everyone", or the people, groups and devices. */
export function ScheduleTargets({ targets }: { targets: ScheduleRow['targets'] }) {
  const { t } = useTranslation('schedules');
  if (targets.everyone) return <StatusChip tone="neutral" label={t('row.everyone')} />;
  const lines = [
    ...targets.users.map((u) => ({
      key: `u${String(u.id)}`,
      to: `/users/${String(u.id)}`,
      label: u.name,
    })),
    ...targets.groups.map((g) => ({
      key: `g${String(g.id)}`,
      to: `/groups/${String(g.id)}`,
      label: t('row.group', { name: g.name }),
    })),
    ...targets.devices.map((d) => ({
      key: `d${String(d.id)}`,
      to: `/devices/${String(d.id)}`,
      label: t('row.device', { name: d.name }),
    })),
  ];
  if (!lines.length) return <Hint component="span">{t('row.nobody')}</Hint>;
  return (
    <>
      {lines.map((l) => (
        <div key={l.key}>
          <AppLink to={l.to}>{l.label}</AppLink>
        </div>
      ))}
    </>
  );
}

/** "Active now, until …" (and "shifted on" when a Shift mode now holds it). */
export function NowMarker({
  on,
  until,
  shifted = false,
  label,
}: {
  on: boolean;
  until: string | null;
  shifted?: boolean;
  label?: string;
}) {
  const { t } = useTranslation('schedules');
  if (!on) return null;
  return (
    <Stack spacing={0.5} sx={{ alignItems: 'flex-start' }}>
      <StatusChip tone="blocked" label={label ?? t('row.active_now')} />
      {until && (
        <Hint component="span">
          <Trans t={t} i18nKey="row.until" components={{ time: <Timestamp value={until} /> }} />
        </Hint>
      )}
      {shifted && (
        <Hint component="span" title={t('row.shifted_title')}>
          {t('row.shifted')}
        </Hint>
      )}
    </Stack>
  );
}
