import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';

import type { SafetyAlert } from '@/api/endpoints/meta';
import { meta } from '@/test/msw/handlers';
import { server } from '@/test/msw/server';
import { renderPage } from '@/test/renderWithProviders';

import { SafetyAlertsBanner } from './SafetyAlertsBanner';

const DEGRADED: SafetyAlert = {
  device_id: 78,
  label: 'Test-S23',
  state: 'degraded',
  reasons: ['no_all_files'],
};

function serve(alerts: SafetyAlert[]) {
  server.use(http.get('/api/v1/meta', () => HttpResponse.json({ ...meta, safety_alerts: alerts })));
}

describe('SafetyAlertsBanner (internal #534)', () => {
  it('says scanning is partial, with a way to the device page', async () => {
    serve([DEGRADED]);
    renderPage(<SafetyAlertsBanner />);

    expect(
      await screen.findByText(/Safety scanning on Test-S23 is only partly working/),
    ).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Open Test-S23' })).toHaveAttribute(
      'href',
      '/devices/78#safety',
    );
  });

  it('says scanning is not working when the app has no access', async () => {
    serve([{ ...DEGRADED, state: 'no_permission', reasons: [] }]);
    renderPage(<SafetyAlertsBanner />);

    expect(
      await screen.findByText(/Safety scanning on Test-S23 isn't working/),
    ).toBeInTheDocument();
  });

  it('acknowledges the phone it names', async () => {
    serve([DEGRADED]);
    let sentTo = '';
    server.use(
      http.post('/api/v1/devices/:id/managed/safety/acknowledge', ({ params }) => {
        sentTo = String(params.id);
        return HttpResponse.json({
          notice: { code: 'managed.safety.acknowledged', text: 'Acknowledged.' },
        });
      }),
    );
    renderPage(<SafetyAlertsBanner />);

    await userEvent.click(
      await screen.findByRole('button', {
        name: 'Acknowledge the safety scanning alert for Test-S23',
      }),
    );

    await expect.poll(() => sentTo).toBe('78');
  });

  it('shows nothing while scanning works everywhere', async () => {
    serve([]);
    const { container } = renderPage(<SafetyAlertsBanner />);
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(container).toBeEmptyDOMElement();
  });
});
