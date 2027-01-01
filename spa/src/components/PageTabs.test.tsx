import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';

import { renderWithRouter } from '@/test/renderWithProviders';

import { PageTabs } from './PageTabs';

const page = (
  <PageTabs
    label="Parts of the page"
    tabs={[
      { id: 'now', label: 'Now', content: <p>What is on now</p> },
      { id: 'apps', label: 'Apps', count: 2, anchors: ['waiting'], content: <p>The apps</p> },
    ]}
  />
);

const show = (address: string) => renderWithRouter([{ path: '/', element: page }], address);

describe('PageTabs', () => {
  it('shows the first part, then the one picked, and names it in the address', async () => {
    const { router } = show('/?from=user:3');
    expect(screen.getByRole('tabpanel', { name: 'Now' })).toHaveTextContent('What is on now');

    await userEvent.click(screen.getByRole('tab', { name: /Apps/ }));

    expect(screen.getByRole('tabpanel')).toHaveTextContent('The apps');
    expect(screen.getByText('What is on now')).not.toBeVisible();
    expect(router.state.location.search).toBe('?from=user%3A3&tab=apps');
  });

  it('keeps what was typed in a part while another one shows', async () => {
    renderWithRouter([
      {
        path: '/',
        element: (
          <PageTabs
            label="Parts of the page"
            tabs={[
              { id: 'now', label: 'Now', content: <input aria-label="A note" /> },
              { id: 'apps', label: 'Apps', content: <p>The apps</p> },
            ]}
          />
        ),
      },
    ]);
    await userEvent.type(screen.getByRole('textbox', { name: 'A note' }), 'Not yet');

    await userEvent.click(screen.getByRole('tab', { name: 'Apps' }));
    expect(screen.queryByRole('textbox', { name: 'A note' })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole('tab', { name: 'Now' }));

    expect(screen.getByRole('textbox', { name: 'A note' })).toHaveValue('Not yet');
  });

  it('names the part a #hash opened, so the address stays in it without the #hash', () => {
    const { router } = show('/?from=user:3#waiting');
    expect(router.state.location.search).toBe('?from=user%3A3&tab=apps');
    expect(router.state.location.hash).toBe('#waiting');
  });

  it('opens the part a link names, or the one its anchor is in', () => {
    const named = show('/?tab=apps');
    expect(screen.getByText('The apps')).toBeInTheDocument();
    named.unmount();

    show('/#waiting');
    expect(screen.getByRole('tab', { name: /Apps/ })).toHaveAttribute('aria-selected', 'true');
  });

  it('says how many wait in a part, and nothing where none do', () => {
    show('/');
    expect(screen.getByRole('tab', { name: 'Apps (2 waiting for you)' })).toBeInTheDocument();
    expect(screen.getByRole('tab', { name: 'Now' })).toBeInTheDocument();
  });

  it('shows the first part for a name it does not know', () => {
    show('/?tab=gone');
    expect(screen.getByRole('tab', { name: 'Now' })).toHaveAttribute('aria-selected', 'true');
  });
});
