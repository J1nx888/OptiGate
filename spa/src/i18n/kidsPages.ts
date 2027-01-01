import { initI18n, withFolderSection } from './init';
import common from './locales/en/common.json';
import kids from './locales/en/kids.json';
import server from './locales/en/server.json';
import watch from './locales/en/watch.json';

/** The namespaces the Kids Dashboard and the Watch page use (internal #360):
 *  the admin app's are about 170 KB the kids' pages never read.
 *  src/test/setup.ts fails a kids' or Watch test that reaches for another. */
const KIDS_PAGE_NAMESPACES = {
  common,
  kids,
  watch,
  server: withFolderSection(server, 'server'),
} as const;

export default initI18n(KIDS_PAGE_NAMESPACES);
