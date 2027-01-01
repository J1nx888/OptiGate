import type { ReportRow } from '@/api/endpoints/report';
import type { CheckNameStart } from '@/components/CheckName';

// The rows the DNS server decided, which Check a name explains: its blocks and the block page's
// rows, all logged under the exact name. A rebinding block is decided on the answer's addresses and
// a sampled allowed row names the site, not the name, so neither has Why?.
const EXPLAINABLE = new Set([
  'dns_hard_deny',
  'dns_category_deny',
  'dns_native_filter_deny',
  'dns_tier_denied',
]);

/** Check a name's start for a row: its name, and its device or else its address; null when the
 *  DNS server didn't decide the row or nothing says who asked. */
export function whyStart(row: ReportRow): CheckNameStart | null {
  if (!row.reason || !EXPLAINABLE.has(row.reason)) return null;
  if (row.device_id !== null) {
    const deviceName = row.device_label ?? row.device_mac;
    return { name: row.domain, who: { device: row.device_id }, deviceName };
  }
  if (row.ip_address) {
    return { name: row.domain, who: { client: row.ip_address }, deviceName: null };
  }
  return null;
}
