import { useMetaQuery } from '@/api/endpoints/meta';

/** The household time zone from GET /meta (UTC until it has loaded). */
export function useHouseholdZone(): string {
  const meta = useMetaQuery();
  return meta.data?.household_time_zone ?? 'UTC';
}
