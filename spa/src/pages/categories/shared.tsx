import { categoryKeys } from '@/api/endpoints/categories';
import { deviceKeys } from '@/api/endpoints/devices';
import { scheduleKeys } from '@/api/endpoints/schedules';
import { userKeys } from '@/api/endpoints/users';

/** Every category change refreshes the category queries and the person,
 *  group and device pages (their Categories cards name categories). */
export const CATEGORY_INVALIDATE = [categoryKeys.all, userKeys.all, deviceKeys.all];

/** Adding a category to a schedule, or taking it out, also refreshes the
 *  schedule queries: the schedule page's category list is the same table
 *  (internal #256). */
export const CATEGORY_SCHEDULE_INVALIDATE = [...CATEGORY_INVALIDATE, scheduleKeys.all];

/** Inline markup allowed in Categories texts, for <Trans components>. */
export const RICH = { code: <code />, strong: <strong /> };
