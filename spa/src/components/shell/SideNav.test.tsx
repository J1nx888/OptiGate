import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';

import { meta } from '@/test/msw/handlers';
import { server } from '@/test/msw/server';
import { renderWithRouter } from '@/test/renderWithProviders';

import { AppShell } from './AppShell';
import { SideNav } from './SideNav';

describe('SideNav', () => {
  it('shows the pending count and the Health alarm from /meta', async () => {
    server.use(
      http.get('/api/v1/meta', () =>
        HttpResponse.json({ ...meta, pending_approval_count: 3, interception_down: true }),
      ),
    );
    renderWithRouter([
      {
        path: '/',
        element: <SideNav variant="permanent" open onClose={() => undefined} />,
      },
    ]);
    const nav = screen.getByRole('navigation', { name: 'Main navigation' });
    const report = within(nav).getByRole('link', { name: /Report/ });
    expect(await within(report).findByText('3')).toBeInTheDocument();
    // Health is a group now; the alarm stays on it while it's closed.
    expect(
      within(within(nav).getByRole('button', { name: /Health/ })).getByText('!'),
    ).toBeInTheDocument();
  });

  it('shows the Health alarm for any red part of the Overview, not only filtering', async () => {
    server.use(
      http.get('/api/v1/meta', () =>
        HttpResponse.json({ ...meta, interception_down: false, health_problems: 1 }),
      ),
    );
    renderWithRouter([
      { path: '/', element: <SideNav variant="permanent" open onClose={() => undefined} /> },
    ]);
    const nav = screen.getByRole('navigation', { name: 'Main navigation' });
    const health = within(nav).getByRole('button', { name: /Health/ });
    expect(await within(health).findByText('!')).toBeInTheDocument();
    expect(health).toHaveTextContent('1 thing needs fixing');
    expect(within(health).getByText('!')).toHaveClass('MuiBadge-colorError');
  });

  it('shows an amber alert when something is only worth a look', async () => {
    server.use(
      http.get('/api/v1/meta', () =>
        HttpResponse.json({ ...meta, health_problems: 0, health_warnings: 2 }),
      ),
    );
    renderWithRouter([
      { path: '/', element: <SideNav variant="permanent" open onClose={() => undefined} /> },
    ]);
    const nav = screen.getByRole('navigation', { name: 'Main navigation' });
    const health = within(nav).getByRole('button', { name: /Health/ });
    expect(await within(health).findByText('2 things worth a look')).toBeInTheDocument();
    expect(within(health).getByText('!')).toHaveClass('MuiBadge-colorWarning');
  });

  it('no Health alert when everything is fine', async () => {
    renderWithRouter([
      { path: '/', element: <SideNav variant="permanent" open onClose={() => undefined} /> },
    ]);
    const nav = screen.getByRole('navigation', { name: 'Main navigation' });
    const health = within(nav).getByRole('button', { name: /Health/ });
    await waitFor(() => {
      expect(health).not.toHaveTextContent(/fixing|worth a look/);
    });
    expect(within(health).queryByText('!')).toBeNull();
  });

  it("on a phone, the menu button carries the Health alert (the sidebar's hidden)", async () => {
    server.use(http.get('/api/v1/meta', () => HttpResponse.json({ ...meta, health_warnings: 1 })));
    renderWithRouter([{ element: <AppShell />, children: [{ path: '/', element: <p>Home</p> }] }]);
    const button = await screen.findByRole('button', {
      name: 'Open menu (Health: 1 thing worth a look)',
    });
    expect(within(button).getByText('!')).toHaveClass('MuiBadge-colorWarning');
  });

  it("marks Integrations and its YouTube page while a kid's request is waiting", async () => {
    server.use(
      http.get('/api/v1/meta', () => HttpResponse.json({ ...meta, youtube_pending_requests: 2 })),
    );
    renderWithRouter([
      { path: '/', element: <SideNav variant="permanent" open onClose={() => undefined} /> },
    ]);
    const nav = screen.getByRole('navigation', { name: 'Main navigation' });
    const group = within(nav).getByRole('button', { name: /Integrations/ });
    expect(await within(group).findByText('2 YouTube requests waiting')).toBeInTheDocument();
    expect(within(group).getByText('!')).toHaveClass('MuiBadge-colorWarning');
    // Health is fine, so it carries no mark.
    expect(within(within(nav).getByRole('button', { name: /Health/ })).queryByText('!')).toBeNull();
    await userEvent.click(group);
    expect(
      within(within(nav).getByRole('link', { name: /YouTube/ })).getByText('!'),
    ).toBeInTheDocument();
    expect(
      within(within(nav).getByRole('link', { name: /Crunchyroll/ })).queryByText('!'),
    ).toBeNull();
  });

  it('no mark on Integrations when nothing is waiting', async () => {
    renderWithRouter([
      { path: '/', element: <SideNav variant="permanent" open onClose={() => undefined} /> },
    ]);
    const group = screen.getByRole('button', { name: 'Integrations' });
    await waitFor(() => {
      expect(group).not.toHaveTextContent(/waiting/);
    });
    expect(within(group).queryByText('!')).toBeNull();
  });

  it("on a phone, the menu button says a YouTube request is waiting (and Health's alert too)", async () => {
    server.use(
      http.get('/api/v1/meta', () =>
        HttpResponse.json({ ...meta, health_problems: 1, youtube_pending_requests: 1 }),
      ),
    );
    renderWithRouter([{ element: <AppShell />, children: [{ path: '/', element: <p>Home</p> }] }]);
    const button = await screen.findByRole('button', {
      name: 'Open menu (Health: 1 thing needs fixing; 1 YouTube request waiting)',
    });
    expect(within(button).getByText('!')).toHaveClass('MuiBadge-colorError');
  });

  it('expands the Integrations group', async () => {
    renderWithRouter([
      { path: '/', element: <SideNav variant="permanent" open onClose={() => undefined} /> },
    ]);
    const group = screen.getByRole('button', { name: 'Integrations' });
    expect(group).toHaveAttribute('aria-expanded', 'false');
    await userEvent.click(group);
    expect(group).toHaveAttribute('aria-expanded', 'true');
    // The link also says whether the integration is on (internal #172).
    expect(await screen.findByRole('link', { name: 'Crunchyroll Off' })).toHaveAttribute(
      'href',
      '/integrations/crunchyroll',
    );
  });

  it('says which integrations are switched on', async () => {
    server.use(
      http.get('/api/v1/meta', () =>
        HttpResponse.json({ ...meta, integrations: { youtube: true, crunchyroll: false } }),
      ),
    );
    renderWithRouter([
      { path: '/', element: <SideNav variant="permanent" open onClose={() => undefined} /> },
    ]);
    await userEvent.click(screen.getByRole('button', { name: 'Integrations' }));
    expect(await screen.findByRole('link', { name: 'YouTube On' })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Crunchyroll Off' })).toBeInTheDocument();
  });

  it('collapses the sidebar and remembers it', async () => {
    renderWithRouter([
      { path: '/', element: <SideNav variant="permanent" open onClose={() => undefined} /> },
    ]);
    await userEvent.click(screen.getByRole('button', { name: 'Toggle sidebar width' }));
    expect(screen.queryByText('Collapse')).not.toBeInTheDocument();
    expect(window.localStorage.getItem('og_ui')).toContain('"sidebarCollapsed":true');
  });

  it('on a phone, the drawer closes after navigating', async () => {
    // jsdom has no matchMedia, so the shell renders its phone layout.
    renderWithRouter(
      [
        {
          element: <AppShell />,
          children: [
            { path: '/', element: <p>Home</p> },
            { path: '/users', element: <p>Users page</p>, handle: { titleKey: 'users' } },
          ],
        },
      ],
      '/',
    );
    await userEvent.click(screen.getByRole('button', { name: 'Open menu' }));
    const drawer = await screen.findByRole('presentation');
    await userEvent.click(within(drawer).getByRole('link', { name: 'Users' }));
    expect(await screen.findByText('Users page')).toBeInTheDocument();
    // Role queries skip hidden elements, so this waits out the close
    // transition; a drawer that stayed open would stay findable.
    await waitFor(() => {
      expect(screen.queryByRole('navigation', { name: 'Main navigation' })).toBeNull();
    });
    // The top bar shows the page title from the route handle.
    expect(screen.getByRole('banner')).toHaveTextContent('Users');
  });
});
