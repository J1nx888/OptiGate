import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { beforeEach, describe, expect, it } from 'vitest';

import type { BlockedService, BlockedServicesResponse } from '@/api/endpoints/blockedServices';
import { noBlockedServices } from '@/test/msw/handlers';
import { unfoldAll } from '@/pages/rules/testFolds';
import { server } from '@/test/msw/server';
import { renderWithRouter } from '@/test/renderWithProviders';

import { ServicesCard } from './ServicesCard';

const service = (id: string, name: string, over: Partial<BlockedService> = {}): BlockedService => ({
  id,
  name,
  group: 'messenger',
  listed: true,
  entry_count: 3,
  skipped: [],
  category: null,
  also_blocked_by: [],
  integration: null,
  ...over,
});

const NOBODY = { is_global: false, user_ids: [], group_ids: [], device_ids: [] };

function serve(over: Partial<BlockedServicesResponse> = {}) {
  const body: BlockedServicesResponse = {
    ...noBlockedServices,
    catalog: { ...noBlockedServices.catalog, updated_at: '2026-11-21T12:00:00Z' },
    items: [
      service('chat', 'Chat', {
        category: {
          id: 7,
          name: 'Chat',
          enabled: true,
          access: { ...NOBODY, user_ids: [5, 6], group_ids: [2] },
          schedule_count: 1,
        },
      }),
      service('reddit', 'Reddit', {
        group: 'social_network',
        also_blocked_by: [
          { id: 3, name: 'Social', count: 4 },
          { id: 9, name: 'Reddit', count: 1 },
        ],
      }),
      service('video', 'Video', {
        group: 'streaming',
        integration: { key: 'youtube', name: 'YouTube', admin_path: 'integrations/youtube' },
        category: { id: 8, name: 'Video', enabled: false, access: NOBODY, schedule_count: 0 },
      }),
    ],
    ...over,
  };
  server.use(http.get('/api/v1/blocked-services', () => HttpResponse.json(body)));
}

function render() {
  return renderWithRouter([{ path: '/categories', element: <ServicesCard /> }], '/categories');
}

beforeEach(unfoldAll);

describe('ServicesCard', () => {
  it('lists every service with its group and who it blocks, under a summary', async () => {
    serve();
    render();
    expect(await screen.findByText(/1 of 3 services on$/)).toBeInTheDocument();
    expect(screen.getByText(/List updated/)).toBeInTheDocument();
    const chat = screen.getByRole('row', { name: /Chat/ });
    expect(chat).toHaveTextContent('Messengers');
    expect(
      within(chat).getByRole('link', { name: '2 people, 1 group, 1 schedule' }),
    ).toHaveAttribute('href', '/categories/7');
    expect(within(chat).getByRole('switch', { name: 'Block Chat' })).toBeChecked();
    const reddit = screen.getByRole('row', { name: /Reddit/ });
    expect(reddit).toHaveTextContent('Off');
    expect(reddit).toHaveTextContent('Also blocked by: Social, Reddit');
    expect(within(reddit).getByRole('link', { name: 'Social' })).toHaveAttribute(
      'href',
      '/categories/3',
    );
    expect(within(chat).queryByText(/Also blocked by/)).toBeNull();
    const video = screen.getByRole('row', { name: /Video/ });
    expect(within(video).getByRole('link', { name: 'Off' })).toHaveAttribute(
      'href',
      '/categories/8',
    );
    expect(within(video).getByRole('switch', { name: 'Block Video' })).not.toBeChecked();
    expect(video).toHaveTextContent('Also blocks the YouTube Watch page');
    expect(within(video).getByRole('link', { name: 'Integrations → YouTube' })).toHaveAttribute(
      'href',
      '/integrations/youtube',
    );
  });

  it('turning a service on sends the switch and shows the notice', async () => {
    serve();
    const sent: unknown[] = [];
    server.use(
      http.patch('/api/v1/blocked-services/reddit', async ({ request }) => {
        sent.push(await request.json());
        return HttpResponse.json({
          notice: {
            code: 'blocked_services.enabled.new',
            text: 'Blocking Reddit for everyone. Choose who on its page.',
            params: { name: 'Reddit' },
            level: 'success',
          },
        });
      }),
    );
    render();
    await userEvent.click(await screen.findByRole('switch', { name: 'Block Reddit' }));
    await waitFor(() => {
      expect(sent).toEqual([{ enabled: true }]);
    });
    expect(
      await screen.findByText('Blocking Reddit for everyone. Choose who on its page.'),
    ).toBeInTheDocument();
  });

  it('the group and name filters narrow the table', async () => {
    serve();
    render();
    await screen.findByRole('row', { name: /Reddit/ });
    await userEvent.click(screen.getByRole('combobox', { name: 'Group' }));
    await userEvent.click(screen.getByRole('option', { name: 'Streaming' }));
    expect(screen.queryByRole('row', { name: /Chat/ })).toBeNull();
    expect(screen.getByRole('row', { name: /Video/ })).toBeInTheDocument();

    await userEvent.click(screen.getByRole('combobox', { name: 'Group' }));
    await userEvent.click(screen.getByRole('option', { name: 'All groups' }));
    await userEvent.type(screen.getByRole('searchbox', { name: /Filter by service name/ }), 'red');
    expect(screen.getByRole('row', { name: /Reddit/ })).toBeInTheDocument();
    expect(screen.queryByRole('row', { name: /Chat/ })).toBeNull();
  });

  it('"rules not used" opens the skipped rules with their reasons, and a dropped service says so', async () => {
    serve({
      items: [
        service('chat', 'Chat', {
          listed: false,
          skipped: [
            { rule: '||chat.example^$dnstype=AAAA', reason: 'dnstype' },
            { rule: '/^chat[0-9]+$/', reason: 'regex' },
          ],
        }),
        service('odd', 'Odd', {
          entry_count: 0,
          skipped: [{ rule: '@@||odd.example^', reason: 'exception' }],
        }),
      ],
    });
    render();
    const row = await screen.findByRole('row', { name: /Chat/ });
    expect(within(row).getByText('No longer listed')).toBeInTheDocument();
    // A dropped service can be turned off, not on.
    expect(within(row).getByRole('switch', { name: 'Block Chat' })).toBeDisabled();
    // So can a service none of whose rules is a domain.
    expect(screen.getByRole('switch', { name: 'Block Odd' })).toBeDisabled();
    await userEvent.click(within(row).getByRole('button', { name: '2 rules not used' }));
    const rules = screen.getByRole('table', { name: /Chat: rules that aren't domains/ });
    expect(within(rules).getByRole('row', { name: /dnstype=AAAA/ })).toHaveTextContent(
      'Only for some record types ($dnstype)',
    );
    expect(within(rules).getByRole('row', { name: /chat\[0-9\]/ })).toHaveTextContent(
      'A /regular expression/: not a domain name',
    );
  });

  it('says when the list was never downloaded, and when the last download failed', async () => {
    serve({ catalog: noBlockedServices.catalog, items: [] });
    const { unmount } = render();
    expect(await screen.findByText(/hasn't been downloaded yet/)).toBeInTheDocument();
    expect(screen.getByText('No services yet.')).toBeInTheDocument();
    unmount();

    serve({ catalog: { ...noBlockedServices.catalog, error: 'HTTP 503' } });
    render();
    expect(await screen.findByText(/The last download failed: HTTP 503/)).toBeInTheDocument();
  });
});
