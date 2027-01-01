/** Whom a page is about, for the "Applies through" wording. */
export type ReachTarget = 'person' | 'group' | 'device';

/** Where a link comes back to, as `?from=`. */
export const withFrom = (path: string, from: string | undefined) =>
  from ? `${path}?from=${from}` : path;

export function scheduleHref(id: number, from?: string): string {
  return withFrom(`/schedules/${String(id)}`, from);
}

export function holidayHref(id: number, from?: string): string {
  return withFrom(`/schedules/holidays/${String(id)}`, from);
}

export function categoryHref(id: number, from?: string): string {
  return withFrom(`/categories/${String(id)}`, from);
}
