import { screen } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';

import { meta } from '@/test/msw/handlers';
import { server } from '@/test/msw/server';
import { renderPage } from '@/test/renderWithProviders';

import { ItemLink } from './ItemLink';

describe('ItemLink', () => {
  it('opens the thing on its service in a new tab, its id encoded (internal #228)', async () => {
    renderPage(
      <ItemLink integration="crunchyroll" kind="show" id="G 1/2">
        Show
      </ItemLink>,
    );
    const link = await screen.findByRole('link', { name: 'Show' });
    expect(link).toHaveAttribute('href', 'https://www.crunchyroll.com/series/G%201%2F2');
    expect(link).toHaveAttribute('target', '_blank');
    expect(link).toHaveAttribute('rel', 'noopener noreferrer');
  });

  it('is plain text without an id or a link for its kind', async () => {
    renderPage(
      <>
        <ItemLink integration="crunchyroll" kind="show" id={null}>
          By name only
        </ItemLink>
        <ItemLink integration="youtube" kind="playlist" id="PL1">
          Playlist
        </ItemLink>
        <ItemLink integration="youtube" kind="video" id="v1">
          Video
        </ItemLink>
      </>,
    );
    await screen.findByRole('link', { name: 'Video' });
    expect(screen.getByText(/By name only/)).toBeInTheDocument();
    expect(screen.queryByRole('link', { name: 'By name only' })).not.toBeInTheDocument();
    expect(screen.queryByRole('link', { name: 'Playlist' })).not.toBeInTheDocument();
  });

  it('links a new integration from its registry entry alone', async () => {
    server.use(
      http.get('/api/v1/meta', () =>
        HttpResponse.json({
          ...meta,
          admin_links: { exampletv: { channel: 'https://tv.example.com/{id}' } },
        }),
      ),
    );
    renderPage(
      <ItemLink integration="exampletv" kind="channel" id="somebody">
        Somebody
      </ItemLink>,
    );
    expect(await screen.findByRole('link', { name: 'Somebody' })).toHaveAttribute(
      'href',
      'https://tv.example.com/somebody',
    );
  });
});
