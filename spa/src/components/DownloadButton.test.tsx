import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { server } from '@/test/msw/server';
import { renderPage } from '@/test/renderWithProviders';

import { DownloadButton } from './DownloadButton';

const PATH = '/api/v1/away-from-home/app/setup-kit';

function captureSaves() {
  const saved: string[] = [];
  const createObjectURL = vi.fn(() => 'blob:kit');
  Object.assign(URL, { createObjectURL, revokeObjectURL: vi.fn() });
  vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (
    this: HTMLAnchorElement,
  ) {
    saved.push(this.download);
  });
  return saved;
}

describe('DownloadButton', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('stays a link to the file', () => {
    renderPage(<DownloadButton href="/away-from-home/app/setup-kit" label="Download setup kit" />);

    expect(screen.getByRole('link', { name: 'Download setup kit' })).toHaveAttribute('href', PATH);
  });

  it('fetches the file itself, trying again after a refused connection, and saves it under its own name (rehearsal 2026-12-09)', async () => {
    const saved = captureSaves();
    let tries = 0;
    server.use(
      http.get(PATH, () => {
        tries += 1;
        if (tries === 1) return HttpResponse.error();
        return new HttpResponse('zip', {
          headers: {
            'Content-Type': 'application/zip',
            'Content-Disposition': 'attachment; filename=optigate-phone-setup-0.1.186.zip',
          },
        });
      }),
    );
    renderPage(<DownloadButton href="/away-from-home/app/setup-kit" label="Download setup kit" />);

    await userEvent.click(screen.getByRole('link', { name: 'Download setup kit' }));

    await waitFor(() => {
      expect(saved).toEqual(['optigate-phone-setup-0.1.186.zip']);
    });
    expect(tries).toBe(2);
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('says so when every try fails', async () => {
    const saved = captureSaves();
    server.use(http.get(PATH, () => HttpResponse.error()));
    renderPage(<DownloadButton href="/away-from-home/app/setup-kit" label="Download setup kit" />);

    await userEvent.click(screen.getByRole('link', { name: 'Download setup kit' }));

    expect(await screen.findByRole('alert')).toHaveTextContent(
      "The download didn't finish. Try again.",
    );
    expect(saved).toEqual([]);
  });
});
