import { screen } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';

import type { RequestsAnswer } from '@/kids/api';
import { RequestsScreen } from '@/kids/RequestsScreen';
import { server } from '@/test/msw/server';
import { renderWatch } from '@/test/renderWatch';

function serve(integration_waiting: Record<string, number>) {
  const answer: RequestsAnswer = {
    recent: [],
    requests: [],
    youtube_waiting: 0,
    integration_waiting,
  };
  server.use(http.get('/kids/api/v1/requests', () => HttpResponse.json(answer)));
}

describe("The Kids Dashboard's Requests page", () => {
  it("says how many Twitch requests wait and opens the Watch page's Twitch tab", async () => {
    serve({ twitch: 2 });
    renderWatch(<RequestsScreen />);
    expect(await screen.findByText('You have 2 Twitch requests waiting.')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'See them on the Watch page' })).toHaveAttribute(
      'href',
      '/watch#twitch',
    );
  });

  it('says nothing when none wait', async () => {
    serve({ twitch: 0 });
    renderWatch(<RequestsScreen />);
    expect(await screen.findByText(/You haven't asked for anything yet/)).toBeInTheDocument();
    expect(screen.queryByText(/Twitch request/)).toBeNull();
  });
});
