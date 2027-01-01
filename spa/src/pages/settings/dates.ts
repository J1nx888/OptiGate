import { DateTime, Settings } from 'luxon';

// As openssl writes a certificate's end: "Mar  5 12:00:00 2036 GMT".
const OPENSSL_DATE = "MMM d HH:mm:ss yyyy 'GMT'";

/** The month a certificate runs out, or null for a date it can't read. */
export function certificateEnd(expires = ''): { month: string; past: boolean } | null {
  const end = DateTime.fromFormat(expires.replace(/\s+/g, ' '), OPENSSL_DATE, {
    zone: 'utc',
    locale: 'en-US',
  });
  if (!end.isValid) return null;
  return {
    month: end.setLocale(Settings.defaultLocale).toLocaleString({ month: 'long', year: 'numeric' }),
    past: end < DateTime.utc(),
  };
}

/** "Eastern Time (America/New_York)": the zone's name as people say it. */
export function zoneName(zone: string): string {
  const spoken = DateTime.now().setZone(zone).toLocaleParts({ timeZoneName: 'longGeneric' });
  const name = spoken.find((part) => part.type === 'timeZoneName')?.value;
  return name && name !== zone ? `${name} (${zone})` : zone;
}
