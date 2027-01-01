import { screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import type { TimePeriod } from '@/api/types';
import { renderPage } from '@/test/renderWithProviders';

import { TimeRangePicker } from './TimeRangePicker';
import { CUSTOM_RANGE } from './timeRange';

const PERIOD: TimePeriod = {
  range: CUSTOM_RANGE,
  start: '2026-10-01T00:00:00Z',
  end: '2026-10-02T00:00:00Z',
  from: '2026-10-01T00:00',
  to: '2026-10-02T00:00',
  unit: 'hour',
  error: null,
  presets: ['24h', '7d'],
  default: '24h',
  max_custom_days: 31,
};

describe('TimeRangePicker', () => {
  it('limits only the start to now: an end after now is allowed (internal #463)', () => {
    renderPage(
      <TimeRangePicker
        period={PERIOD}
        value={{ range: CUSTOM_RANGE, from: '2026-10-01T00:00', to: '2026-10-02T00:00' }}
        onChange={() => undefined}
      />,
    );

    const [from, to] = screen.getAllByDisplayValue(/2026-10-0/);
    expect(from).toHaveAttribute('max');
    expect(to).not.toHaveAttribute('max');
  });
});
