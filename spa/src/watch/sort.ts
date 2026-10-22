/** `best` is the order the search gave (only offered for searches). */
export type VideoSort = 'best' | 'newest' | 'oldest';

/** Sort a list of videos by the date they were posted. Videos with no
 *  known date go last either way; `best` leaves the order alone. */
export function sortByDate<T extends { published_at: string | null }>(
  videos: readonly T[],
  sort: VideoSort,
): T[] {
  if (sort === 'best') return [...videos];
  const sign = sort === 'newest' ? -1 : 1;
  return [...videos].sort((a, b) => {
    if (a.published_at === b.published_at) return 0;
    if (a.published_at === null) return 1;
    if (b.published_at === null) return -1;
    return a.published_at < b.published_at ? -sign : sign;
  });
}
