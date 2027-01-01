import { useQueryClient } from '@tanstack/react-query';

import { awayKeys, type SafetyFinding } from '@/api/endpoints/awayFromHome';
import { metaKeys } from '@/api/endpoints/meta';

/** The list as the box just made it, so that nothing on the page waits for
 *  the reload that follows. */
export function useAlertCache() {
  const client = useQueryClient();
  const write = (next: (alerts: SafetyFinding[]) => SafetyFinding[]) => {
    client.setQueryData<SafetyFinding[]>(awayKeys.safetyAlerts, (alerts) => alerts && next(alerts));
  };

  return {
    change: (ids: readonly number[], to: (alert: SafetyFinding) => Partial<SafetyFinding>) => {
      write((alerts) =>
        alerts.map((alert) => (ids.includes(alert.id) ? { ...alert, ...to(alert) } : alert)),
      );
    },
    remove: (ids: readonly number[]) => {
      write((alerts) => alerts.filter((alert) => !ids.includes(alert.id)));
    },
    /** Everything under the menu's counts, the list too. */
    reload: () => {
      void client.invalidateQueries({ queryKey: metaKeys.all });
    },
  };
}
