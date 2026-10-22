import { categoryKeys } from '@/api/endpoints/categories';
import { deviceKeys } from '@/api/endpoints/devices';
import { lookupKeys } from '@/api/endpoints/lookups';
import { scheduleKeys } from '@/api/endpoints/schedules';
import { userKeys } from '@/api/endpoints/users';

/** Every device or group change refreshes the device queries, the Users
 *  pages (a user's devices), the schedules (gaps, overrides), the category
 *  pages (who their schedules apply to and whether they are on) and the
 *  entity pickers. */
export const DEVICE_INVALIDATE = [
  deviceKeys.all,
  userKeys.all,
  scheduleKeys.all,
  categoryKeys.all,
  lookupKeys.entities,
];

/** Inline markup allowed in Devices texts, for <Trans components>. */
export const RICH = { strong: <strong />, code: <code /> };
