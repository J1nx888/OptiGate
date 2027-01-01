import type { ComponentType } from 'react';

import { collect } from './folders';

/** What an integration folder's kids.ts exports as KIDS: a card the Kids
 *  Dashboard shows under the tiles while the folder's service tile is
 *  there (the integration is on for the device's person). */
export interface KidsCard {
  key: string;
  Card: ComponentType;
}

interface KidsModule {
  KIDS?: KidsCard;
}

/** Every integration folder's Kids Dashboard card, in name order. */
export const KIDS_FOLDERS: readonly KidsCard[] = collect(
  import.meta.glob('./*/kids.ts', { eager: true }),
  (module) => (module as KidsModule).KIDS,
);
