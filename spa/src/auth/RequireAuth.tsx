import { useQueryClient } from '@tanstack/react-query';
import { useEffect } from 'react';
import { Navigate, Outlet, useLocation } from 'react-router';

import { authKeys, useSessionQuery } from '@/api/endpoints/auth';
import { ApiError } from '@/api/errors';
import { FullPageSpinner } from '@/components/FullPageSpinner';
import { QueryState } from '@/components/QueryState';

import { useAuthStore } from './authStore';

const UNAUTHORIZED = 401;

/** Wraps every signed-in route. Fetches the session once per page load
 *  (the cookie is HttpOnly, so this is the only way to know), then either
 *  renders the route or sends the admin to /login?next=<where they were>.
 *  Only a 401 means signed out: a server error or a dropped connection
 *  offers Retry instead (internal #463). */
export function RequireAuth() {
  const location = useLocation();
  const queryClient = useQueryClient();
  const status = useAuthStore((s) => s.status);
  const setSession = useAuthStore((s) => s.setSession);
  const markSignedOut = useAuthStore((s) => s.markSignedOut);
  const session = useSessionQuery();
  const unauthorized = session.isError && ApiError.from(session.error).status === UNAUTHORIZED;

  useEffect(() => {
    if (session.data) setSession(session.data);
    else if (unauthorized) markSignedOut();
  }, [session.data, unauthorized, setSession, markSignedOut]);

  // Signed out (here, or by a 401 from any call): the cached session is
  // stale, and must not sign the admin back in on the next visit.
  useEffect(() => {
    if (status === 'signed_out') queryClient.removeQueries({ queryKey: authKeys.session });
  }, [status, queryClient]);

  if (status === 'signed_out') {
    const next = `${location.pathname}${location.search}${location.hash}`;
    return <Navigate to={`/login?next=${encodeURIComponent(next)}`} replace />;
  }
  if (status === 'unknown' && session.isError && !unauthorized) {
    return <QueryState query={session}>{() => null}</QueryState>;
  }
  if (status === 'unknown') return <FullPageSpinner />;
  return <Outlet />;
}
