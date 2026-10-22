import { useCallback } from 'react';
import { useSearchParams } from 'react-router';

export interface ListParams {
  page: number;
  perPage: number | undefined;
  q: string;
  get: (name: string) => string | null;
  /** Merge changes; setting page/per_page/q/filters resets page to 1 unless given. */
  update: (changes: Record<string, string | number | null | undefined>) => void;
}

/** List state (page, page size, search, filters) lives in the URL, as it
 *  did in the legacy pages, so reload, back/forward and shared links keep it. */
export function useListParams(): ListParams {
  const [params, setParams] = useSearchParams();
  const update = useCallback(
    (changes: Record<string, string | number | null | undefined>) => {
      setParams(
        (prev) => {
          const next = new URLSearchParams(prev);
          if (!('page' in changes)) next.delete('page');
          for (const [key, value] of Object.entries(changes)) {
            if (value === null || value === undefined || value === '') next.delete(key);
            else next.set(key, String(value));
          }
          return next;
        },
        { replace: false },
      );
    },
    [setParams],
  );
  const perPage = params.get('per_page');
  return {
    page: Math.max(1, Number(params.get('page') ?? '1') || 1),
    perPage: perPage ? Number(perPage) : undefined,
    q: params.get('q') ?? '',
    get: (name) => params.get(name),
    update,
  };
}
