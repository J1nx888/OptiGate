import { render, screen, waitFor, within } from '@testing-library/react';
import i18n from 'i18next';
import { http, HttpResponse } from 'msw';
import type { RouteObject } from 'react-router';
import { beforeAll, describe, expect, it, vi } from 'vitest';

import { SideNav } from '@/components/shell/SideNav';
import { TopBar } from '@/components/shell/TopBar';
import { router } from '@/router';
import { meta } from '@/test/msw/handlers';
import { server } from '@/test/msw/server';
import { renderWithRouter } from '@/test/renderWithProviders';
import { SECTIONS } from '@/watch/sections';

import { useIntegrationText } from './text';

// A made-up integration folder, as import.meta.glob would find it.
const example = vi.hoisted(() => ({
  ExamplePage: () => 'example main page',
  ExampleHelp: () => 'example help page',
  Label: () => 'Example',
  Section: () => 'example section',
}));

vi.mock('@/integrations/admin', () => ({
  ADMIN_FOLDERS: [
    {
      key: 'example',
      pages: [
        {
          path: '',
          load: () => Promise.resolve({ ExamplePage: example.ExamplePage }),
          name: 'ExamplePage',
        },
        {
          path: 'help',
          load: () => Promise.resolve({ ExampleHelp: example.ExampleHelp }),
          name: 'ExampleHelp',
        },
      ],
    },
  ],
}));

vi.mock('@/integrations/watch', () => ({
  WATCH_FOLDERS: [{ key: 'example', Label: example.Label, Section: example.Section }],
}));

function findRoute(routes: RouteObject[], path: string): RouteObject | undefined {
  for (const route of routes) {
    if (route.path === path) return route;
    const found = route.children && findRoute(route.children, path);
    if (found) return found;
  }
  return undefined;
}

beforeAll(() => {
  // A folder's text.json is its own namespace (./text.ts).
  i18n.addResourceBundle('en', 'example', { nav: 'Example TV', greeting: 'Hello {{name}}' });
});

describe('an integration folder', () => {
  it('gets a sidebar entry that says whether it is on', async () => {
    server.use(
      http.get('/api/v1/meta', () =>
        HttpResponse.json({ ...meta, integrations: { ...meta.integrations, example: true } }),
      ),
    );
    renderWithRouter([
      { path: '/', element: <SideNav variant="permanent" open onClose={() => undefined} /> },
    ]);
    const nav = screen.getByRole('navigation', { name: 'Main navigation' });
    const link = within(nav).getByRole('link', { name: /Example TV/ });
    expect(link).toHaveAttribute('href', '/integrations/example');
    expect(await within(link).findByText('On')).toBeInTheDocument();
  });

  it('gets its pages under /integrations/<key>, lazy-loaded and titled from its text', async () => {
    const main = findRoute(router.routes, 'integrations/example');
    const help = findRoute(router.routes, 'integrations/example/help');
    expect(main?.handle).toEqual({ titleKey: 'integration:example' });
    expect(help?.handle).toEqual({ titleKey: 'integration:example' });
    const lazy = main?.lazy as () => Promise<{ Component: unknown }>;
    expect((await lazy()).Component).toBe(example.ExamplePage);
  });

  it('titles its pages with its own name', async () => {
    renderWithRouter([
      {
        path: '/',
        handle: { titleKey: 'integration:example' },
        element: <TopBar />,
      },
    ]);
    await waitFor(() => {
      expect(document.title).toMatch(/^Example TV · /);
    });
  });

  it('gets a Watch section after YouTube’s', () => {
    expect(SECTIONS.map((section) => section.key)).toEqual(['youtube', 'example']);
  });

  it('reads its own text', () => {
    function Greeting() {
      const text = useIntegrationText('example');
      return <p>{text('greeting', { name: 'Ana' })}</p>;
    }
    render(<Greeting />);
    expect(screen.getByText('Hello Ana')).toBeInTheDocument();
  });
});
