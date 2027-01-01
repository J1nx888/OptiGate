import type { WatchSection } from '@/watch/sections';

import { collect } from './folders';

interface WatchModule {
  WATCH?: WatchSection;
}

/** Every integration folder's Watch section (its watch.ts's WATCH), in name
 *  order. */
export const WATCH_FOLDERS: readonly WatchSection[] = collect(
  import.meta.glob('./*/watch.ts', { eager: true }),
  (module) => (module as WatchModule).WATCH,
);
