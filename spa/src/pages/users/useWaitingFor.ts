import { useSafetyFindingsQuery } from '@/api/endpoints/awayFromHome';
import { type Home, useHomeQuery } from '@/api/endpoints/home';
import { AlertGroup } from '@/pages/alerts/AlertGroup';
import { isWaitingAlert } from '@/pages/alerts/waitingAlert';

/** Home's lists with only this child's things in them. An integration
 *  folder's requests are counted for the household, so they stay on Home. */
const onlyOf = (home: Home, userId: number): Home => ({
  ...home,
  children: home.children.filter((child) => child.id === userId),
  apps: home.apps.filter((app) => app.user_id === userId),
  time_requests: home.time_requests.filter((request) => request.user_id === userId),
  site_requests: home.site_requests.filter((row) => row.user_id === userId),
  youtube_requests: home.youtube_requests.filter((r) => r.requester.user_id === userId),
  folder_requests: {},
});

/** What waits for a parent about one child: the same things as on Home and
 *  the Alerts page. `count` is 0 until both are loaded. */
export function useWaitingFor(userId: number) {
  const home = useHomeQuery();
  const findings = useSafetyFindingsQuery();
  const theirs = home.data && onlyOf(home.data, userId);
  const alerts = AlertGroup.of(
    (findings.data ?? []).filter((alert) => alert.user_id === userId && isWaitingAlert(alert)),
  );
  const requests = theirs
    ? theirs.apps.length +
      theirs.time_requests.length +
      theirs.site_requests.length +
      theirs.youtube_requests.length
    : 0;

  return { home, findings, theirs, alerts, requests, count: alerts.length + requests };
}

export type WaitingFor = ReturnType<typeof useWaitingFor>;
