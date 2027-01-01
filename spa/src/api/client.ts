import axios, { type AxiosError } from 'axios';

import { ApiError } from './errors';

interface AuthHooks {
  getCsrfToken: () => string | null;
  onUnauthorized: () => void;
}

let authHooks: AuthHooks = {
  getCsrfToken: () => null,
  onUnauthorized: () => undefined,
};

/** Called once by the auth store (the internal planning notes). */
export function configureAuth(hooks: AuthHooks): void {
  authHooks = hooks;
}

const SAFE_METHODS = new Set(['GET', 'HEAD', 'OPTIONS']);

/** Default timeout; long-running calls (category sync, restore) pass their own. */
export const DEFAULT_TIMEOUT_MS = 30_000;
export const LONG_TIMEOUT_MS = 180_000;

/** Where the API lives, for the few requests a page element makes itself (a video's player). */
export const API_BASE = '/api/v1';

export const api = axios.create({
  baseURL: API_BASE,
  timeout: DEFAULT_TIMEOUT_MS,
  headers: { Accept: 'application/json' },
});

/** The client of a page with no admin session (the Kids Dashboard, the
 *  Watch app): no CSRF token, and every request carries `marker`, a header
 *  its server side refuses a change without, so another site can't send
 *  one. Every failure is an ApiError. */
export function pageClient(baseURL: string, marker: string) {
  const client = axios.create({
    baseURL,
    timeout: DEFAULT_TIMEOUT_MS,
    headers: { Accept: 'application/json', [marker]: '1' },
  });
  client.interceptors.response.use(
    (response) => response,
    (error: unknown) => Promise.reject(ApiError.from(error)),
  );
  return client;
}

api.interceptors.request.use((config) => {
  const method = (config.method ?? 'get').toUpperCase();
  if (!SAFE_METHODS.has(method)) {
    const token = authHooks.getCsrfToken();
    if (token) config.headers.set('X-CSRF-Token', token);
    // The server takes a change only as JSON or an upload
    // (dashboard/webapi/guards.py), so a call with nothing to send sends an
    // empty object. A DELETE may go without a body.
    if (config.data === undefined && method !== 'DELETE') config.data = {};
  }
  return config;
});

api.interceptors.response.use(
  (response) => response,
  (error: AxiosError) => {
    const apiError = ApiError.from(error);
    // A 401 from anything except the login call itself means the session is
    // gone (expired, revoked, logged out in another tab).
    if (apiError.status === 401 && !error.config?.url?.endsWith('/auth/login')) {
      authHooks.onUnauthorized();
    }
    return Promise.reject(apiError);
  },
);
