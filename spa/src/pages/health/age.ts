import type { TFunction } from 'i18next';

/** "42 seconds" / "3 minutes" / "5 hours" / "2 days", same thresholds as
 *  dashboard/diagnostic_poller_status.describe_age (now formatted here, so
 *  it can be translated). */
export function formatAge(t: TFunction<'health'>, seconds: number | null): string {
  if (seconds === null) return t('age.unknown');
  if (seconds < 120) return t('age.seconds', { count: seconds });
  if (seconds < 7200) return t('age.minutes', { count: Math.floor(seconds / 60) });
  if (seconds < 172800) return t('age.hours', { count: Math.floor(seconds / 3600) });
  return t('age.days', { count: Math.floor(seconds / 86400) });
}

/** An ARP-stall incident's length: "4m 12s" or "12s" (classic
 *  _arp_stall_duration_display). */
export function formatDuration(t: TFunction<'health'>, totalSeconds: number): string {
  const minutes = Math.floor(totalSeconds / 60);
  const seconds = totalSeconds % 60;
  return minutes
    ? t('arp_stalls.duration_minutes', { minutes, seconds })
    : t('arp_stalls.duration_seconds', { seconds });
}
