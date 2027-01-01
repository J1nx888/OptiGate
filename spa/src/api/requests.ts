import { api } from './client';
import type { NoticeResponse } from './types';

/** The body of a change's answer: a Notice, unless the call says otherwise.
 *  A long-running call (a subscription fetch) passes its own timeout. */
export const post = async <T = NoticeResponse>(url: string, body?: unknown, timeout?: number) =>
  (await api.post<T>(url, body, timeout ? { timeout } : undefined)).data;

export const put = async <T = NoticeResponse>(url: string, body: unknown) =>
  (await api.put<T>(url, body)).data;

export const del = async <T = NoticeResponse>(url: string) => (await api.delete<T>(url)).data;
