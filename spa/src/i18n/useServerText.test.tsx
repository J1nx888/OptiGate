import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { renderHook } from '@testing-library/react';
import type { ReactNode } from 'react';
import { describe, expect, it } from 'vitest';

import { type Meta, metaKeys } from '@/api/endpoints/meta';
import { ApiError } from '@/api/errors';

import { useServerText } from './useServerText';

function setup(zone = 'America/New_York') {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const meta: Meta = {
    household_time_zone: zone,
    pending_approval_count: 0,
    interception_down: false,
    interception_off: null,
    away_not_seen: [],
    checkins_stopped: [],
    needs_parent: 0,
    update_available: null,
    safety_alerts: [],
    safety_findings: [],
    remote: false,
    health_problems: 0,
    health_warnings: 0,
    youtube_pending_requests: 0,
    integration_requests: {},
    integrations: {},
    admin_links: {},
  };
  queryClient.setQueryData(metaKeys.all, meta);
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
  );
  return renderHook(() => useServerText(), { wrapper }).result.current;
}

describe('useServerText', () => {
  it('translates a known code', () => {
    const translate = setup();
    expect(translate({ code: 'auth.invalid_credentials', text: 'x' })).toBe(
      "That username or password isn't right.",
    );
  });

  it("falls back to the server's English text for an unknown code, trimmed", () => {
    const translate = setup();
    expect(translate({ code: 'no.such.code', text: '  Server wording.' })).toBe('Server wording.');
  });

  it('translates an ApiError (English text in `message`)', () => {
    const translate = setup();
    expect(translate(new ApiError(429, 'auth.rate_limited', 'x'))).toBe(
      'Too many failed login attempts. Wait a minute and try again.',
    );
    expect(translate(new ApiError(0, 'nope', 'Plain message'))).toBe('Plain message');
  });

  it('interpolates params', () => {
    const translate = setup();
    expect(translate({ code: 'validation.required', params: { field: 'username' } })).toBe(
      'username is required.',
    );
  });

  it('shows *_at timestamps in the household zone', () => {
    const translate = setup('America/New_York');
    expect(
      translate({
        code: 'no.such.code',
        text: 'Paused until {{until_at}}.',
        params: { until_at: '2026-09-29T20:00:00Z' },
      }),
    ).toBe('Paused until 09/29/2026, 4:00 PM EDT.');
  });

  it('appends a follow-up sentence', () => {
    const translate = setup();
    expect(
      translate({
        code: 'auth.logout.done',
        followup: { code: 'no.such.code', text: 'See you soon.' },
      }),
    ).toBe('Signed out. See you soon.');
  });
});
