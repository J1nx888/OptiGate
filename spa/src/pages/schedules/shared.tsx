import { categoryKeys } from '@/api/endpoints/categories';
import { deviceKeys } from '@/api/endpoints/devices';
import { holidayKeys } from '@/api/endpoints/holidays';
import { scheduleKeys } from '@/api/endpoints/schedules';
import { siteCheckKeys } from '@/api/endpoints/siteCheck';
import { userKeys } from '@/api/endpoints/users';

/** Every schedule change refreshes the schedule queries, the person, group
 *  and device pages (they list the schedules that reach them), the
 *  category pages (each lists the schedules it is in, internal #256) and an
 *  answer of "Can they open it?". */
export const SCHEDULE_INVALIDATE = [
  scheduleKeys.all,
  userKeys.all,
  deviceKeys.all,
  categoryKeys.all,
  siteCheckKeys.all,
];

/** A holiday changes which windows apply, so it refreshes everything a
 *  schedule change does (internal #276). */
export const HOLIDAY_INVALIDATE = [holidayKeys.all, ...SCHEDULE_INVALIDATE];

/** Inline markup allowed in Schedules texts, for <Trans components>. */
export const RICH = { strong: <strong /> };
