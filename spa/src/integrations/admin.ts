import { collect } from './folders';

/** One page of an integration's admin area, lazy-loaded like every page
 *  (router.tsx). */
export interface AdminPage {
  /** Under /integrations/<key>; '' is its main page. */
  path: string;
  load: () => Promise<Record<string, unknown>>;
  /** The module's export. */
  name: string;
}

/** What an integration folder's admin.ts exports as ADMIN. Its sidebar
 *  entry and page titles are the `nav` text of its namespace (text.json). */
export interface AdminIntegration {
  key: string;
  pages: readonly AdminPage[];
}

interface AdminModule {
  ADMIN?: AdminIntegration;
}

/** Every integration folder's admin area, in name order. */
export const ADMIN_FOLDERS: readonly AdminIntegration[] = collect(
  import.meta.glob('./*/admin.ts', { eager: true }),
  (module) => (module as AdminModule).ADMIN,
);
