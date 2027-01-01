import { Navigate, useLocation } from 'react-router';

import type { RulesTab } from './sections';

/** An address from before the Rules page (/schedules, /domains?q=…): opens
 *  the tab it became, with its query and #hash, so old bookmarks work. */
export function RulesRedirect({ tab }: { tab: RulesTab }) {
  const { search, hash } = useLocation();
  const params = new URLSearchParams(search);
  params.set('tab', tab);
  return <Navigate to={{ pathname: '/rules', search: params.toString(), hash }} replace />;
}
