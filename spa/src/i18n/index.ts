import { defaultNS, initI18n, supportedLanguages, withFolderSection } from './init';
import auth from './locales/en/auth.json';
import away from './locales/en/away.json';
import categories from './locales/en/categories.json';
import common from './locales/en/common.json';
import devices from './locales/en/devices.json';
import domains from './locales/en/domains.json';
import events from './locales/en/events.json';
import health from './locales/en/health.json';
import home from './locales/en/home.json';
import integrations from './locales/en/integrations.json';
import kids from './locales/en/kids.json';
import nav from './locales/en/nav.json';
import report from './locales/en/report.json';
import rules from './locales/en/rules.json';
import schedules from './locales/en/schedules.json';
import server from './locales/en/server.json';
import settings from './locales/en/settings.json';
import users from './locales/en/users.json';
import watch from './locales/en/watch.json';

export { defaultNS, supportedLanguages };

/** Every namespace: the admin app's, and the types (i18next.d.ts). The
 *  kids' pages load fewer (./kidsPages.ts). */
export const resources = {
  en: {
    common,
    nav,
    home,
    auth,
    server: withFolderSection(server, 'server'),
    report: withFolderSection(report, 'report'),
    users,
    away,
    integrations,
    domains,
    categories,
    schedules,
    rules,
    devices,
    health,
    events,
    settings,
    watch,
    kids,
  },
} as const;

export default initI18n(resources.en);
