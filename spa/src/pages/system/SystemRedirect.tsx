import { Navigate, useLocation } from 'react-router';

import { type SettingsGroup, type SettingKey, type SystemTab, systemPath } from './sections';

/** Names a link could give a part of Health by its card, before each part
 *  was a row of its own. */
const OLD_ANCHORS: Partial<Record<string, string>> = {
  '#dnsServer': '#dns',
  '#dnsPinning': '#dns-pinning',
  '#nicLive': '#nic',
  '#devicePerformance': '#device',
  '#ipv6Watch': '#ipv6',
};

/** An address from before the System page: opens the tab it became, at what
 *  its #hash names, else at the settings that were on it. */
export function SystemRedirect({ tab, at }: { tab: SystemTab; at?: SettingKey | SettingsGroup }) {
  const { hash } = useLocation();
  const fallback = at ? `#${at}` : '';
  return <Navigate to={`${systemPath(tab)}${OLD_ANCHORS[hash] ?? (hash || fallback)}`} replace />;
}
