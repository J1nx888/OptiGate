import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen } from '@testing-library/react';
import type { ReactElement } from 'react';
import { describe, expect, it } from 'vitest';

import { type Meta, metaKeys } from '@/api/endpoints/meta';

import { Timestamp } from './Timestamp';

function renderIn(zone: string, ui: ReactElement) {
  const queryClient = new QueryClient();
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
  return render(<QueryClientProvider client={queryClient}>{ui}</QueryClientProvider>);
}

describe('Timestamp', () => {
  it('renders a <time> in the household zone, keeping the UTC value as dateTime', () => {
    renderIn('America/New_York', <Timestamp value="2026-09-24T20:00:00Z" />);
    const time = screen.getByText('09/24/2026, 4:00 PM EDT');
    expect(time.tagName).toBe('TIME');
    expect(time).toHaveAttribute('dateTime', '2026-09-24T20:00:00Z');
  });

  it('shows a dash for an empty value, or the given placeholder', () => {
    const { rerender } = renderIn('UTC', <Timestamp value={null} />);
    expect(screen.getByText('—')).toBeInTheDocument();
    rerender(
      <QueryClientProvider client={new QueryClient()}>
        <Timestamp value={null} empty="Never" />
      </QueryClientProvider>,
    );
    expect(screen.getByText('Never')).toBeInTheDocument();
  });
});
