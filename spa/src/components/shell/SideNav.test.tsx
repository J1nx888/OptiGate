import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';

import { meta } from '@/test/msw/handlers';
import { server } from '@/test/msw/server';
import { renderWithRouter } from '@/test/renderWithProviders';

import { AppShell } from './AppShell';
import { SideNav } from './SideNav';

describe('SideNav', () => {
  it('counts what waits for a parent on Home and shows the Health alarm', async () => {
    server.use(
      http.get('/api/v1/meta', () =>
        HttpResponse.json({ ...meta, needs_parent: 3, interception_down: true }),
      ),
    );
    renderWithRouter([
      {
        path: '/',
        element: <SideNav variant="permanent" open onClose={() => undefined} />,
      },
    ]);
    const nav = screen.getByRole('navigation', { name: 'Main navigation' });
    const home = within(nav).getByRole('link', { name: /Home/ });
    expect(await within(home).findByText('3')).toBeInTheDocument();
    // System carries Health's alarm.
    expect(
      within(within(nav).getByRole('link', { name: /System/ })).getByText('!'),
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
    const health = within(nav).getByRole('link', { name: /System/ });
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
    const health = within(nav).getByRole('link', { name: /System/ });
    expect(await within(health).findByText('2 things worth a look')).toBeInTheDocument();
    expect(within(health).getByText('!')).toHaveClass('MuiBadge-colorWarning');
  });

  it('no Health alert when everything is fine', async () => {
    renderWithRouter([
      { path: '/', element: <SideNav variant="permanent" open onClose={() => undefined} /> },
    ]);
    const nav = screen.getByRole('navigation', { name: 'Main navigation' });
    const health = within(nav).getByRole('link', { name: /System/ });
    await waitFor(() => {
      expect(health).not.toHaveTextContent(/fixing|worth a look/);
    });
    expect(within(health).queryByText('!')).toBeNull();
  });

  it("on a phone, More carries the Health alert (the sidebar's hidden)", async () => {
    server.use(http.get('/api/v1/meta', () => HttpResponse.json({ ...meta, health_warnings: 1 })));
    renderWithRouter([{ element: <AppShell />, children: [{ path: '/', element: <p>Home</p> }] }]);
    const button = await screen.findByRole('button', {
      name: 'More (Health: 1 thing worth a look)',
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
    expect(within(within(nav).getByRole('link', { name: /System/ })).queryByText('!')).toBeNull();
    expect(
      within(within(nav).getByRole('link', { name: /YouTube/ })).getByText('!'),
    ).toBeInTheDocument();
    expect(
      within(within(nav).getByRole('link', { name: /Crunchyroll/ })).queryByText('!'),
    ).toBeNull();
  });

  it("marks Integrations while an integration folder's request is waiting", async () => {
    server.use(
      http.get('/api/v1/meta', () =>
        HttpResponse.json({ ...meta, integration_requests: { example: 1, other: 0 } }),
      ),
    );
    renderWithRouter([
      { path: '/', element: <SideNav variant="permanent" open onClose={() => undefined} /> },
    ]);
    const nav = screen.getByRole('navigation', { name: 'Main navigation' });
    const group = within(nav).getByRole('button', { name: /Integrations/ });
    // The folder words it (its requests_alert text); this one has none.
    expect(await within(group).findByText('example: 1')).toBeInTheDocument();
    expect(within(group).getByText('!')).toHaveClass('MuiBadge-colorWarning');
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

  it('on a phone, the bottom bar goes to the daily pages and counts what waits', async () => {
    server.use(http.get('/api/v1/meta', () => HttpResponse.json({ ...meta, needs_parent: 4 })));
    renderWithRouter([
      {
        element: <AppShell />,
        children: [{ path: '/', element: <p>Home</p>, handle: { titleKey: 'home' } }],
      },
    ]);
    const bar = screen.getByRole('navigation', { name: 'Quick navigation' });
    const home = within(bar).getByRole('link', { name: /Home/ });
    expect(await within(home).findByText('4')).toBeInTheDocument();
    expect(home).toHaveAttribute('aria-current', 'page');
    expect(
      within(bar)
        .getAllByRole('link')
        .map((link) => link.getAttribute('href')),
    ).toEqual(['/home', '/users', '/devices', '/report']);
  });

  it.each([
    ['report', 'page'],
    ['alerts', 'true'],
    ['system', null],
  ] as const)('on a phone, Activity is marked on its pages: %s', (titleKey, marked) => {
    renderWithRouter([
      {
        element: <AppShell />,
        children: [{ path: '/', element: <p>Here</p>, handle: { titleKey } }],
      },
    ]);
    const bar = screen.getByRole('navigation', { name: 'Quick navigation' });
    const activity = within(bar).getByRole('link', { name: 'Activity' });
    expect(activity).toHaveAttribute('href', '/report');
    expect(activity.getAttribute('aria-current')).toBe(marked);
  });

  it('opens the group of the page shown', () => {
    renderWithRouter([
      {
        path: '/',
        element: <SideNav variant="permanent" open onClose={() => undefined} />,
        handle: { titleKey: 'alerts' },
      },
    ]);
    expect(screen.getByRole('button', { name: 'Activity' })).toHaveAttribute(
      'aria-expanded',
      'true',
    );
    expect(screen.getByRole('link', { name: 'Alerts' })).toHaveAttribute('href', '/alerts');
  });

  it("marks a page's entry on its own address and on a detail page with another one", () => {
    const menu = {
      element: <SideNav variant="permanent" open onClose={() => undefined} />,
      handle: { titleKey: 'rules' },
    };
    const { unmount } = renderWithRouter([{ path: '/rules', ...menu }], '/rules?tab=sites');
    expect(screen.getByRole('link', { name: 'Rules' })).toHaveAttribute('aria-current', 'page');
    expect(screen.getByRole('link', { name: 'Children' })).not.toHaveAttribute('aria-current');
    unmount();

    renderWithRouter([{ path: '/schedules/:scheduleId', ...menu }], '/schedules/3');
    const rules = screen.getByRole('link', { name: 'Rules' });
    expect(rules).toHaveAttribute('aria-current', 'true');
    expect(rules).toHaveClass('Mui-selected');
  });

  it('leaves a Ctrl or middle click to the browser, which opens a new tab', () => {
    renderWithRouter([
      { path: '/', element: <SideNav variant="permanent" open onClose={() => undefined} /> },
    ]);
    const taken: boolean[] = [];
    const note = (event: Event) => {
      taken.push(event.defaultPrevented);
      event.preventDefault(); // jsdom has no tabs to open
    };
    window.addEventListener('click', note);
    const rules = screen.getByRole('link', { name: 'Rules' });
    fireEvent.click(rules, { ctrlKey: true });
    fireEvent.click(rules, { button: 1 });
    fireEvent.click(rules);
    window.removeEventListener('click', note);
    expect(taken).toEqual([false, false, true]);
  });

  it('shows the integrations, Away from home first, until a parent folds them', async () => {
    renderWithRouter([
      { path: '/', element: <SideNav variant="permanent" open onClose={() => undefined} /> },
    ]);
    const group = screen.getByRole('button', { name: 'Integrations' });
    expect(group).toHaveAttribute('aria-expanded', 'true');
    const all = screen.getByRole('link', { name: 'All integrations' });
    expect(all).toHaveAttribute('href', '/integrations');
    const away = await screen.findByRole('link', { name: 'Away from home Off' });
    expect(away).toHaveAttribute('href', '/integrations/away-from-home');
    const links = screen.getAllByRole('link');
    expect(links.indexOf(away)).toBe(links.indexOf(all) + 1);
    // The link also says whether the integration is on (internal #172).
    expect(await screen.findByRole('link', { name: 'Crunchyroll Off' })).toHaveAttribute(
      'href',
      '/integrations/crunchyroll',
    );
    await userEvent.click(group);
    expect(group).toHaveAttribute('aria-expanded', 'false');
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

  it('widens the collapsed sidebar to show a group that is opened', async () => {
    renderWithRouter([
      { path: '/', element: <SideNav variant="permanent" open onClose={() => undefined} /> },
    ]);
    await userEvent.click(screen.getByRole('button', { name: 'Toggle sidebar width' }));
    expect(screen.queryByText('Activity')).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: 'Activity' }));

    expect(screen.getByText('Collapse')).toBeInTheDocument();
    expect(await screen.findByRole('link', { name: 'Alerts' })).toBeInTheDocument();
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
    await userEvent.click(screen.getByRole('button', { name: 'More' }));
    const drawer = await screen.findByRole('presentation');
    await userEvent.click(within(drawer).getByRole('link', { name: 'Children' }));
    expect(await screen.findByText('Users page')).toBeInTheDocument();
    // Role queries skip hidden elements, so this waits out the close
    // transition; a drawer that stayed open would stay findable.
    await waitFor(() => {
      expect(screen.queryByRole('navigation', { name: 'Main navigation' })).toBeNull();
    });
    // The top bar shows the page title from the route handle.
    expect(screen.getByRole('banner')).toHaveTextContent('Children');
  });
});
