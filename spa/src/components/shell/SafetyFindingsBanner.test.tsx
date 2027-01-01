import { screen } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';

import { meta } from '@/test/msw/handlers';
import { server } from '@/test/msw/server';
import { renderPage } from '@/test/renderWithProviders';

import { SafetyFindingsBanner } from './SafetyFindingsBanner';

describe('SafetyFindingsBanner', () => {
  it('names each phone with new alerts and links to its alerts', async () => {
    server.use(
      http.get('/api/v1/meta', () =>
        HttpResponse.json({
          ...meta,
          safety_findings: [{ device_id: 4, label: "Alex's phone", user_id: 5, new: 2 }],
        }),
      ),
    );
    renderPage(<SafetyFindingsBanner />);

    expect(await screen.findByText("2 new safety alerts on Alex's phone.")).toBeInTheDocument();
    expect(screen.getByRole('link', { name: "See the alerts on Alex's phone" })).toHaveAttribute(
      'href',
      '/alerts?child=5',
    );
  });
});
