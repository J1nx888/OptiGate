import { screen, waitFor, within } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';

import { meta } from '@/test/msw/handlers';
import { server } from '@/test/msw/server';
import { renderWithRouter } from '@/test/renderWithProviders';

import { OLD_SYSTEM_ADDRESSES } from './oldAddresses';
import { SystemPage } from './SystemPage';

beforeEach(() => {
  Element.prototype.scrollIntoView = () => undefined;
  // What each tab loads and shows has its own tests.
  server.use(http.get('/api/v1/*', () => new Promise<never>(() => undefined)));
});

afterEach(() => {
  // jsdom has none of its own.
  Reflect.deleteProperty(Element.prototype, 'scrollIntoView');
});

const show = (address: string) =>
  renderWithRouter(
    [{ path: '/system', element: <SystemPage /> }, ...OLD_SYSTEM_ADDRESSES],
    address,
  );

describe('SystemPage', () => {
  it('has Health, Settings and Events, Health first', () => {
    show('/system');
    const tabs = within(screen.getByRole('tablist', { name: 'System' })).getAllByRole('tab');
    expect(tabs.map((tab) => tab.textContent)).toEqual(['Health', 'Settings', 'Events']);
    expect(screen.getByRole('tab', { name: 'Health' })).toHaveAttribute('aria-selected', 'true');
  });

  it('Health says how many parts need a look, whichever tab is open', async () => {
    server.use(
      http.get('/api/v1/meta', () =>
        HttpResponse.json({ ...meta, health_problems: 1, health_warnings: 2 }),
      ),
    );
    show('/system?tab=events');
    const health = screen.getByRole('tab', { name: /^Health/ });
    await waitFor(() => {
      expect(health).toHaveTextContent('3');
    });
  });

  it.each([
    ['/health', '?tab=health', ''],
    ['/health/overview', '?tab=health', ''],
    ['/health/interception#dns-pinning', '?tab=health', '#dns-pinning'],
    ['/health/interception#interception-switch', '?tab=health', '#interception-switch'],
    ['/health/host#tuning', '?tab=health', '#tuning'],
    ['/health/host#ipv6Watch', '?tab=health', '#ipv6'],
    ['/health/events', '?tab=events', ''],
    ['/events', '?tab=events', ''],
    ['/settings', '?tab=settings', ''],
    ['/settings/general', '?tab=settings', '#you'],
    ['/settings/general#updates', '?tab=settings', '#updates'],
    ['/settings/security', '?tab=settings', '#you'],
    ['/settings/network', '?tab=settings', '#home-network'],
    ['/settings/troubleshooting', '?tab=settings', '#help-page'],
    ['/settings/devices', '?tab=settings', '#many-devices'],
    ['/settings/backup', '?tab=settings', '#backup-and-updates'],
  ])('the old address %s opens what it became', async (address, search, hash) => {
    const { router } = show(address);
    await screen.findByRole('tablist', { name: 'System' });
    expect(router.state.location).toMatchObject({ pathname: '/system', search, hash });
  });
});
