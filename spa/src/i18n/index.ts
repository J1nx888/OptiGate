import i18n from 'i18next';
import { Settings as LuxonSettings } from 'luxon';
import { initReactI18next } from 'react-i18next';

import { formattingLocale } from '../datetime/locale';

import auth from './locales/en/auth.json';
import categories from './locales/en/categories.json';
import common from './locales/en/common.json';
import devices from './locales/en/devices.json';
import domains from './locales/en/domains.json';
import events from './locales/en/events.json';
import health from './locales/en/health.json';
import integrations from './locales/en/integrations.json';
import kids from './locales/en/kids.json';
import nav from './locales/en/nav.json';
import report from './locales/en/report.json';
import schedules from './locales/en/schedules.json';
import server from './locales/en/server.json';
import settings from './locales/en/settings.json';
import users from './locales/en/users.json';
import watch from './locales/en/watch.json';

export const defaultNS = 'common';

export const resources = {
  en: {
    common,
    nav,
    auth,
    server,
    report,
    users,
    integrations,
    domains,
    categories,
    schedules,
    devices,
    health,
    events,
    settings,
    watch,
    kids,
  },
} as const;

export const supportedLanguages = ['en'] as const;

void i18n.use(initReactI18next).init({
  lng: 'en',
  fallbackLng: 'en',
  supportedLngs: [...supportedLanguages],
  defaultNS,
  ns: Object.keys(resources.en),
  resources,
  // Resources are bundled, so initialise synchronously: the first render
  // already has translations. (Option name in i18next >= 24.)
  initAsync: false,
  interpolation: { escapeValue: false }, // React escapes; never use dangerouslySetInnerHTML with t()
});

// Luxon formats dates and times in the browser's locale for the UI
// language (en-US: 10/02/2026, 6:00 PM).
LuxonSettings.defaultLocale = formattingLocale(i18n.language);
i18n.on('languageChanged', (lng) => {
  LuxonSettings.defaultLocale = formattingLocale(lng);
  document.documentElement.lang = lng;
});

export default i18n;
