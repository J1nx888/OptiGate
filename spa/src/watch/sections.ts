import type { ComponentType } from 'react';

import { WATCH_FOLDERS } from '@/integrations/watch';

import type { Me, SectionAvailability } from './api';
import { YouTubeLabel, YouTubeSection } from './YouTubeSection';

export interface WatchSectionProps {
  me: Me;
  /** Whether this section plays for the viewer here, else why. */
  availability: SectionAvailability;
}

/** One integration's part of the Watch page. `key` is its registry key,
 *  matching `me.integrations`. */
export interface WatchSection {
  key: string;
  /** Its tab's name, when the page has more than one section. */
  Label: ComponentType;
  Section: ComponentType<WatchSectionProps>;
}

/** YouTube's, then each integration folder's (spa/src/integrations). */
export const SECTIONS: readonly WatchSection[] = [
  { key: 'youtube', Label: YouTubeLabel, Section: YouTubeSection },
  ...WATCH_FOLDERS,
];
