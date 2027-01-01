import '@testing-library/jest-dom/vitest';
import '../auth/authStore';

import { cleanup } from '@testing-library/react';
import { afterAll, afterEach, beforeAll, expect } from 'vitest';

import { useAuthStore } from '../auth/authStore';
import { useConfirmStore } from '../stores/confirmStore';
import { useNoticeStore } from '../stores/noticeStore';
import { useUiStore } from '../stores/uiStore';
import { server } from './msw/server';

// A test of the Kids Dashboard or the Watch page (in src/kids/ or
// src/watch/, or rendering with renderWatch, as an integration folder's
// Watch section does) gets only the namespaces those pages load (internal #360),
// so a translation from an admin namespace fails here instead of showing
// as a raw key on a kid's screen.
const TEST_SOURCES = import.meta.glob<string>('../**/*.test.{ts,tsx}', {
  query: '?raw',
  import: 'default',
});
async function isKidsPageTest(path: string): Promise<boolean> {
  if (/[\\/]src[\\/](kids|watch)[\\/]/.test(path)) {
    return true;
  }
  const normalized = path.replaceAll('\\', '/');
  const source = Object.entries(TEST_SOURCES).find(([key]) =>
    normalized.endsWith(key.slice(2)),
  )?.[1];
  return source !== undefined && (await source()).includes('@/test/renderWatch');
}
const { default: i18n } = (await isKidsPageTest(expect.getState().testPath ?? ''))
  ? await import('../i18n/kidsPages')
  : await import('../i18n');

// The app's own namespaces, by file name; an integration folder's text
// is allowed to be missing (useIntegrationText falls back to the key).
const APP_NAMESPACES = new Set(
  Object.keys(import.meta.glob('../i18n/locales/en/*.json')).map((path) =>
    path.replace(/^.*\/|\.json$/g, ''),
  ),
);
const unloadedNamespaces = new Set<string>();
i18n.options.saveMissing = true;
i18n.options.missingKeyHandler = (_lngs, ns) => {
  if (APP_NAMESPACES.has(ns) && !i18n.hasResourceBundle('en', ns)) {
    unloadedNamespaces.add(ns);
  }
};

const initialStores = {
  auth: useAuthStore.getState(),
  notice: useNoticeStore.getState(),
  confirm: useConfirmStore.getState(),
  ui: useUiStore.getState(),
};

// Any request a test didn't expect is a failure, not a silent pass.
beforeAll(() => {
  server.listen({ onUnhandledRequest: 'error' });
});

// The server refuses a change that isn't JSON or an upload
// (dashboard/webapi/guards.py); the handlers accept anything, so a test
// fails here instead.
const BODYLESS_OK = new Set(['GET', 'HEAD', 'OPTIONS', 'DELETE']);
const ACCEPTED_TYPES = ['application/json', 'multipart/form-data'];
const refusedByServer: string[] = [];
server.events.on('request:start', ({ request }) => {
  const type = (request.headers.get('content-type') ?? '').split(';')[0]?.trim() ?? '';
  const bodyless = BODYLESS_OK.has(request.method) && type === '';
  if (!bodyless && !ACCEPTED_TYPES.includes(type)) {
    refusedByServer.push(
      `${request.method} ${new URL(request.url).pathname} (${type || 'no body'})`,
    );
  }
});

// Vitest globals are off, so Testing Library's automatic cleanup isn't
// registered; do it explicitly.
afterEach(() => {
  cleanup();
  const unloaded = [...unloadedNamespaces];
  unloadedNamespaces.clear();
  expect(unloaded, 'translated from a namespace this page does not load').toEqual([]);
  const refused = refusedByServer.splice(0);
  expect(refused, 'sent a change the server would refuse as not JSON').toEqual([]);
  server.resetHandlers();
  // Zustand stores are module singletons; reset them between tests.
  useAuthStore.setState(initialStores.auth, true);
  useNoticeStore.setState(initialStores.notice, true);
  useConfirmStore.setState(initialStores.confirm, true);
  useUiStore.setState(initialStores.ui, true);
  window.localStorage.clear();
});

afterAll(() => {
  server.close();
});
