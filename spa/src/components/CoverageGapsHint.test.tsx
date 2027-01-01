import { screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { zoneAbbreviation } from '@/datetime/format';
import { renderPage } from '@/test/renderWithProviders';

import { CoverageGapsHint } from './CoverageGapsHint';

describe('CoverageGapsHint', () => {
  it('one hint per target, spans in the household zone joined with commas', async () => {
    renderPage(
      <CoverageGapsHint
        gaps={[
          {
            kind: 'user',
            id: 1,
            label: 'Alex',
            gaps: [
              { start: '2026-09-29T00:00:00Z', end: '2026-09-29T00:30:00Z' },
              { start: '2026-09-30T02:00:00Z', end: '2026-09-30T04:00:00Z' },
            ],
          },
          {
            kind: 'device',
            id: 7,
            label: 'iPad',
            gaps: [{ start: '2026-09-29T02:00:00Z', end: '2026-09-29T11:00:00Z' }],
          },
        ]}
      >
        {(spans, gap) => `${gap.label}: ${spans}`}
      </CoverageGapsHint>,
    );
    // The meta query (household zone) resolves to America/New_York. A weekly
    // window has no date, so it carries the zone's abbreviation for today.
    const zone = zoneAbbreviation('America/New_York');
    expect(
      await screen.findByText(`Alex: Mon 8:00 PM–8:30 PM, Tue 10:00 PM–12:00 AM ${zone}`),
    ).toBeInTheDocument();
    expect(screen.getByText(`iPad: Mon 10:00 PM–Tue 7:00 AM ${zone}`)).toBeInTheDocument();
  });
});
