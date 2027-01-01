import { useQueryClient } from '@tanstack/react-query';
import { useEffect, useRef, useState } from 'react';

import { useTimeZones } from '@/api/endpoints/lookups';
import { type SettingsView, settingsApi, settingsKeys } from '@/api/endpoints/settings';

/** While the time zone was never saved, the browser's own is saved once, by
 *  itself. Returns it then, to say so, until another one is saved. */
export function useDetectedTimeZone({ household }: SettingsView): string | null {
  const zones = useTimeZones();
  const queryClient = useQueryClient();
  const [detected, setDetected] = useState<string | null>(null);
  const tried = useRef(false);
  const unset = household.household_time_zone_unset;
  useEffect(() => {
    if (tried.current || !unset || !zones.data) return;
    tried.current = true;
    let zone: string | undefined;
    try {
      zone = Intl.DateTimeFormat().resolvedOptions().timeZone;
    } catch {
      return;
    }
    if (!zone || !zones.data.includes(zone)) return;
    const found = zone;
    void settingsApi
      .saveHousehold({ household_time_zone: found })
      .then(() => {
        setDetected(found);
        return queryClient.invalidateQueries({ queryKey: settingsKeys.all });
      })
      .catch(() => undefined);
  }, [unset, zones.data, queryClient]);
  return detected === household.household_time_zone ? detected : null;
}
