import { blockedServiceKeys } from '@/api/endpoints/blockedServices';
import { categoryKeys } from '@/api/endpoints/categories';
import { deviceKeys } from '@/api/endpoints/devices';
import { scheduleKeys } from '@/api/endpoints/schedules';
import { siteCheckKeys } from '@/api/endpoints/siteCheck';
import { userKeys } from '@/api/endpoints/users';

/** Every category change refreshes the category queries, the Services card (a service is a category)
 *  the person, group and device pages (their Categories cards name categories), the schedules (they
 *  name and count theirs), and an answer of "Can they open it?". */
export const CATEGORY_INVALIDATE = [
  categoryKeys.all,
  blockedServiceKeys.all,
  userKeys.all,
  deviceKeys.all,
  scheduleKeys.all,
  siteCheckKeys.all,
];

/** Inline markup allowed in Categories texts, for <Trans components>. */
export const RICH = { code: <code />, strong: <strong /> };
