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

export const api = axios.create({
  baseURL: '/api/v1',
  timeout: DEFAULT_TIMEOUT_MS,
  headers: { Accept: 'application/json' },
});

api.interceptors.request.use((config) => {
  const method = (config.method ?? 'get').toUpperCase();
  if (!SAFE_METHODS.has(method)) {
    const token = authHooks.getCsrfToken();
    if (token) config.headers.set('X-CSRF-Token', token);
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
