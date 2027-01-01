import { act, renderHook, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { useForm } from 'react-hook-form';
import { useLocation } from 'react-router';
import { describe, expect, it } from 'vitest';

import { api } from '@/api/client';
import { ApiError } from '@/api/errors';
import type { NoticeResponse } from '@/api/types';
import { RhfTextField } from '@/components/form/RhfTextField';
import { useNoticeStore } from '@/stores/noticeStore';
import { meta } from '@/test/msw/handlers';
import { server } from '@/test/msw/server';
import { renderPage } from '@/test/renderWithProviders';

import { useActionMutation } from './useActionMutation';
import { type ListParams, useListParams } from './useListParams';
import { useServerFieldErrors } from './useServerFieldErrors';

const notice = (code: string, text: string): NoticeResponse => ({
  notice: { code, text, params: {}, level: 'success' },
});

describe('useActionMutation', () => {
  function Action({ onError }: { onError?: (e: ApiError) => boolean }) {
    const mutation = useActionMutation<{ name: string }>({
      mutationFn: async (vars) => (await api.post<NoticeResponse>('/things', vars)).data,
      invalidate: [['things']],
      onError,
    });
    return (
      <button
        type="button"
        onClick={() => {
          mutation.mutate({ name: 'x' });
        }}
      >
        Go
      </button>
    );
  }

  it('toasts the notice, sends the CSRF header and refreshes the listed queries and meta', async () => {
    let csrf: string | null = null;
    let metaFetches = 0;
    server.use(
      http.post('/api/v1/things', ({ request }) => {
        csrf = request.headers.get('X-CSRF-Token');
        return HttpResponse.json(notice('auth.logout.done', 'x'));
      }),
      http.get('/api/v1/meta', () => {
        metaFetches++;
        return HttpResponse.json(meta);
      }),
    );
    const { queryClient } = renderPage(<Action />);
    queryClient.setQueryData(['things'], 1); // no observer: stays marked invalid
    await waitFor(() => {
      expect(metaFetches).toBe(1); // the Notifier's time-zone lookup
    });
    await userEvent.click(screen.getByRole('button', { name: 'Go' }));
    expect(await screen.findByText('Signed out.')).toBeInTheDocument();
    expect(csrf).toBe('test-csrf');
    await waitFor(() => {
      expect(queryClient.getQueryState(['things'])?.isInvalidated).toBe(true);
    });
    // /meta is in use (nav badges, time zone), so invalidating refetches it.
    await waitFor(() => {
      expect(metaFetches).toBe(2);
    });
  });

  it('toasts a server error as an error notice', async () => {
    server.use(
      http.post('/api/v1/things', () =>
        HttpResponse.json({ error: { code: 'auth.csrf', text: 'x', params: {} } }, { status: 403 }),
      ),
    );
    renderPage(<Action />);
    await userEvent.click(screen.getByRole('button', { name: 'Go' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'This request is missing its security token.',
    );
    expect(useNoticeStore.getState().queue[0]?.level).toBe('error');
  });

  it('skips the toast when the page handled the error itself', async () => {
    server.use(
      http.post('/api/v1/things', () =>
        HttpResponse.json(
          { error: { code: 'validation.required', text: 'x', params: {}, field: 'name' } },
          { status: 400 },
        ),
      ),
    );
    let seen: ApiError | null = null;
    renderPage(
      <Action
        onError={(e) => {
          seen = e;
          return true;
        }}
      />,
    );
    await userEvent.click(screen.getByRole('button', { name: 'Go' }));
    await waitFor(() => {
      expect(seen).not.toBeNull();
    });
    expect(seen).toBeInstanceOf(ApiError);
    expect(useNoticeStore.getState().queue).toHaveLength(0);
  });

  it('is forgotten soon after its page goes, with what it sent and got back', async () => {
    server.use(
      http.post('/api/v1/things', () => HttpResponse.json(notice('auth.logout.done', 'x'))),
    );
    const { queryClient, unmount } = renderPage(<Action />);
    await userEvent.click(screen.getByRole('button', { name: 'Go' }));
    await screen.findByText('Signed out.');
    const kept = () => queryClient.getMutationCache().getAll();
    expect(kept()).toHaveLength(1);

    unmount();

    await waitFor(() => {
      expect(kept()).toHaveLength(0);
    });
  });
});

describe('useListParams', () => {
  let params: ListParams | undefined;
  let search = '';
  function Probe() {
    params = useListParams();
    search = useLocation().search;
    return null;
  }

  it('reads page, per_page and q from the URL', () => {
    renderPage(<Probe />, { path: '/devices?page=3&per_page=100&q=tv', pattern: '/devices' });
    expect(params?.page).toBe(3);
    expect(params?.perPage).toBe(100);
    expect(params?.q).toBe('tv');
    expect(params?.get('missing')).toBeNull();
  });

  it('falls back to page 1 for a bad page number', () => {
    renderPage(<Probe />, { path: '/devices?page=-4', pattern: '/devices' });
    expect(params?.page).toBe(1);
  });

  it('a filter change resets the page and drops empty values', () => {
    renderPage(<Probe />, { path: '/devices?page=3&q=tv&group=2', pattern: '/devices' });
    act(() => {
      params?.update({ q: 'kitchen', group: '' });
    });
    expect(search).toBe('?q=kitchen');
    act(() => {
      params?.update({ page: 2 });
    });
    expect(search).toBe('?q=kitchen&page=2');
  });
});

describe('useServerFieldErrors', () => {
  function Form() {
    const { control, setError } = useForm<{ username: string }>({
      defaultValues: { username: '' },
    });
    const toField = useServerFieldErrors(setError, ['username']);
    return (
      <>
        <RhfTextField name="username" control={control} label="Username" />
        <button
          type="button"
          onClick={() => {
            handled.push(
              toField(new ApiError(409, 'no.such.code', 'Username taken.', {}, 'username')),
              toField(new ApiError(400, 'x', 'Other.', {}, 'password')),
              toField(new ApiError(500, 'x', 'No field.')),
            );
          }}
        >
          Fail
        </button>
      </>
    );
  }
  const handled: boolean[] = [];

  it('puts an error that names a known field on that field, and reports the rest', async () => {
    renderPage(<Form />);
    await userEvent.click(screen.getByRole('button', { name: 'Fail' }));
    expect(handled).toEqual([true, false, false]);
    expect(await screen.findByText('Username taken.')).toBeInTheDocument();
    expect(screen.getByLabelText('Username')).toHaveAttribute('aria-invalid', 'true');
  });
});

describe('renderHook sanity', () => {
  it('useListParams needs a router (it is always rendered inside one)', () => {
    expect(() => renderHook(() => useListParams())).toThrow();
  });
});
