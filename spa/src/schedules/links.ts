/** Whom a page is about, for the "Applies through" wording. */
export type ReachTarget = 'person' | 'group' | 'device';

/** Where a schedule or category link comes back to, as `?from=`. */
const withFrom = (path: string, from: string | undefined) => (from ? `${path}?from=${from}` : path);

export function scheduleHref(id: number, from?: string): string {
  return withFrom(`/schedules/${String(id)}`, from);
}

export function categoryHref(id: number, from?: string): string {
  return withFrom(`/categories/${String(id)}`, from);
}
