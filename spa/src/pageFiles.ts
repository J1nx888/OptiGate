const RELOADED_KEY = 'optigate-reloaded-version';

/** A page's code couldn't be loaded: usually the dashboard was updated
 *  while this tab was open, and the old version's files are gone. */
export class PageFilesMissing extends Error {}

export async function loadPageFiles<T>(load: () => Promise<T>): Promise<T> {
  try {
    return await load();
  } catch (cause) {
    throw new PageFilesMissing('page files missing', { cause });
  }
}

/** Whether to reload the tab by itself for `error`: once for each version
 *  (its script's hashed name), so it can never go on forever. */
export function takeReload(error: unknown, version = import.meta.url): boolean {
  if (!(error instanceof PageFilesMissing)) return false;
  try {
    if (sessionStorage.getItem(RELOADED_KEY) === version) return false;
    sessionStorage.setItem(RELOADED_KEY, version);
    return true;
  } catch {
    // Without storage it couldn't know that it had already reloaded.
    return false;
  }
}
