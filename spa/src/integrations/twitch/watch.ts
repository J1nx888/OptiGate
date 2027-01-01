import type { WatchSection } from '@/watch/sections';

import { TwitchLabel, TwitchSection } from './TwitchSection';

/** Twitch's section of the Watch page (spa/src/integrations/watch.ts). */
export const WATCH: WatchSection = { key: 'twitch', Label: TwitchLabel, Section: TwitchSection };
