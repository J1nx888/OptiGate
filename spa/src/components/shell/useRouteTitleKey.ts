import { useMatches } from 'react-router';

import type { NavTitleKey } from '@/navigation';
import type { RouteHandle } from '@/router';

/** The menu page the open route belongs to: a detail page has its list's. */
export function useRouteTitleKey(): NavTitleKey | undefined {
  const matches = useMatches();
  for (let i = matches.length - 1; i >= 0; i--) {
    const handle = matches[i]?.handle as RouteHandle | undefined;
    if (handle?.titleKey) return handle.titleKey;
  }
  return undefined;
}
