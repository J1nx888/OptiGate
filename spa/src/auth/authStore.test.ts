import { AxiosHeaders, type InternalAxiosRequestConfig } from 'axios';
import { afterEach, describe, expect, it } from 'vitest';

import { api } from '@/api/client';

import { useAuthStore } from './authStore';

const session = {
  username: 'admin',
  csrf_token: 'csrf-123',
  expires_at: '2026-10-06T00:00:00Z',
  idle_timeout_seconds: 43200,
  remote: false,
  admin_phone: null,
};

/** Runs the request interceptors the auth store installed, without a network call. */
async function prepared(method: string): Promise<InternalAxiosRequestConfig> {
  let config: InternalAxiosRequestConfig = { method, url: '/x', headers: new AxiosHeaders() };
  // Axios keeps interceptors in `handlers`; each entry has `fulfilled`.
  const handlers = (
    api.interceptors.request as unknown as {
      handlers: ({
        fulfilled: (
          c: InternalAxiosRequestConfig,
        ) => InternalAxiosRequestConfig | Promise<InternalAxiosRequestConfig>;
      } | null)[];
    }
  ).handlers;
  for (const handler of handlers) {
    if (handler) config = await handler.fulfilled(config);
  }
  return config;
}

describe('authStore', () => {
  afterEach(() => {
    useAuthStore.getState().markSignedOut();
  });

  it('adds the CSRF token to writes but not to reads', async () => {
    useAuthStore.getState().setSession(session);
    expect((await prepared('post')).headers.get('X-CSRF-Token')).toBe('csrf-123');
    expect((await prepared('get')).headers.get('X-CSRF-Token')).toBeUndefined();
  });

  it('sends no CSRF header once signed out', async () => {
    useAuthStore.getState().setSession(session);
    useAuthStore.getState().markSignedOut();
    expect((await prepared('delete')).headers.get('X-CSRF-Token')).toBeUndefined();
    expect(useAuthStore.getState().status).toBe('signed_out');
  });
});
