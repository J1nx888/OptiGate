import { create } from 'zustand';

import { configureAuth } from '@/api/client';
import type { SessionInfo } from '@/api/endpoints/auth';

export type AuthStatus = 'unknown' | 'signed_in' | 'signed_out';

interface AuthState {
  status: AuthStatus;
  username: string | null;
  // Kept in memory only (never localStorage): a reload fetches it again
  // from GET /auth/session using the HttpOnly cookie.
  csrfToken: string | null;
  // Signed in from an admin phone away from home (internal #247): a few
  // actions work only from the home network.
  remote: boolean;
  adminPhone: string | null;
  setSession: (session: SessionInfo) => void;
  markSignedOut: () => void;
}

export const useAuthStore = create<AuthState>()((set) => ({
  status: 'unknown',
  username: null,
  csrfToken: null,
  remote: false,
  adminPhone: null,
  setSession: (session) => {
    set({
      status: 'signed_in',
      username: session.username,
      csrfToken: session.csrf_token,
      remote: session.remote,
      adminPhone: session.admin_phone,
    });
  },
  markSignedOut: () => {
    set({ status: 'signed_out', username: null, csrfToken: null, remote: false, adminPhone: null });
  },
}));

configureAuth({
  getCsrfToken: () => useAuthStore.getState().csrfToken,
  onUnauthorized: () => {
    useAuthStore.getState().markSignedOut();
  },
});
