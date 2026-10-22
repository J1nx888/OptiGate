import { useEffect } from 'react';
import { Navigate, Outlet, useLocation } from 'react-router';

import { useSessionQuery } from '@/api/endpoints/auth';
import { FullPageSpinner } from '@/components/FullPageSpinner';

import { useAuthStore } from './authStore';

/** Wraps every signed-in route. Fetches the session once per page load
 *  (the cookie is HttpOnly, so this is the only way to know), then either
 *  renders the route or sends the admin to /login?next=<where they were>. */
export function RequireAuth() {
  const location = useLocation();
  const status = useAuthStore((s) => s.status);
  const setSession = useAuthStore((s) => s.setSession);
  const markSignedOut = useAuthStore((s) => s.markSignedOut);
  const session = useSessionQuery();

  useEffect(() => {
    if (session.data) setSession(session.data);
    else if (session.isError) markSignedOut();
  }, [session.data, session.isError, setSession, markSignedOut]);

  if (status === 'signed_out') {
    const next = `${location.pathname}${location.search}`;
    return <Navigate to={`/login?next=${encodeURIComponent(next)}`} replace />;
  }
  if (status === 'unknown') return <FullPageSpinner />;
  return <Outlet />;
}
