import { useMutation, useQuery } from '@tanstack/react-query';

import { api } from '../client';
import type { NoticeResponse } from '../types';

export interface SessionInfo {
  username: string;
  csrf_token: string;
  expires_at: string;
  idle_timeout_seconds: number;
  /** Signed in from an admin phone away from home (internal #247). */
  remote: boolean;
  admin_phone: string | null;
}

export interface LoginInput {
  username: string;
  password: string;
}

export const authKeys = {
  session: ['auth', 'session'] as const,
};

export async function fetchSession(): Promise<SessionInfo> {
  const { data } = await api.get<SessionInfo>('/auth/session');
  return data;
}

export async function login(input: LoginInput): Promise<SessionInfo> {
  const { data } = await api.post<SessionInfo>('/auth/login', input);
  return data;
}

export async function logout(): Promise<NoticeResponse> {
  const { data } = await api.post<NoticeResponse>('/auth/logout', {});
  return data;
}

export function useSessionQuery() {
  return useQuery({
    queryKey: authKeys.session,
    queryFn: fetchSession,
    retry: false,
    staleTime: Infinity,
  });
}

export function useLoginMutation() {
  return useMutation({ mutationFn: login });
}

export function useLogoutMutation() {
  return useMutation({ mutationFn: logout });
}
