import '@testing-library/jest-dom/vitest';
import '../i18n';
import '../auth/authStore';

import { cleanup } from '@testing-library/react';
import { afterAll, afterEach, beforeAll } from 'vitest';

import { useAuthStore } from '../auth/authStore';
import { useConfirmStore } from '../stores/confirmStore';
import { useNoticeStore } from '../stores/noticeStore';
import { useUiStore } from '../stores/uiStore';
import { server } from './msw/server';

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

// Vitest globals are off, so Testing Library's automatic cleanup isn't
// registered; do it explicitly.
afterEach(() => {
  cleanup();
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
