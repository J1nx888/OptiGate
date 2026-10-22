import { categoryKeys } from '@/api/endpoints/categories';
import { deviceKeys } from '@/api/endpoints/devices';
import { scheduleKeys } from '@/api/endpoints/schedules';
import { userKeys } from '@/api/endpoints/users';

/** Every schedule change refreshes the schedule queries, the person, group
 *  and device pages (they list the schedules that reach them) and the
 *  category pages (each lists the schedules it is in, internal #256). */
export const SCHEDULE_INVALIDATE = [
  scheduleKeys.all,
  userKeys.all,
  deviceKeys.all,
  categoryKeys.all,
];

/** Inline markup allowed in Schedules texts, for <Trans components>. */
export const RICH = { strong: <strong /> };
