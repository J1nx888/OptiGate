/** Integration folders in the SPA (docs/architecture/integration-folders.md).
 *  An integration's screens live in spa/src/integrations/<name>/; shared
 *  code finds them with Vite's import.meta.glob and never names one, so a
 *  copy without the folder simply has no such pages. Each surface globs its
 *  own file (admin.ts, watch.ts, text.json), so a page bundle only takes
 *  what it shows. */

/** A folder's name is the integration's registry key. */
const NAME = /^\.\/([a-z][a-z0-9_]*)\/[^/]+$/;

/** The folder name in a glob path such as './example/admin.ts', or null
 *  for a name that can't be an integration key. */
export function folderName(path: string): string | null {
  return NAME.exec(path)?.[1] ?? null;
}

/** What each folder exports, by folder name, in name order. An export whose
 *  key isn't its folder's name is a programming error and throws. */
export function collect<T extends { key: string }>(
  modules: Record<string, unknown>,
  pick: (module: unknown) => T | undefined,
): T[] {
  const found: T[] = [];
  for (const path of Object.keys(modules).sort()) {
    const name = folderName(path);
    const entry = name ? pick(modules[path]) : undefined;
    if (!name || !entry) continue;
    if (entry.key !== name) {
      throw new Error(`integrations/${name}: the key must be '${name}', not '${entry.key}'`);
    }
    found.push(entry);
  }
  return found;
}
