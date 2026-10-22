import type { AreaStatus, HealthView } from '@/api/endpoints/health';

export type { AreaKey, AreaStatus, Tone } from '@/api/endpoints/health';

/** The server's status for one part (services/health.health_summary -- the
 *  same rules feed the sidebar's "!"), or undefined. */
export function areaStatus(view: HealthView, area: AreaStatus['area']): AreaStatus | undefined {
  return view.summary.find((a) => a.area === area);
}

/** Where a part's details are: its page and the card's anchor. */
export function detailsPath(a: AreaStatus): string {
  return `/health/${a.page}#${a.anchor}`;
}
