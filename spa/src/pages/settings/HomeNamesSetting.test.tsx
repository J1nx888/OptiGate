import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';

import type { LocalNamesResponse } from '@/api/endpoints/localNames';
import { server } from '@/test/msw/server';
import { renderPage } from '@/test/renderWithProviders';

import { HomeNamesSetting } from './HomeNamesSetting';

const listing: LocalNamesResponse = {
  items: [{ id: 1, name: 'printer.home', answer: '192.168.1.50', note: 'Hall printer' }],
  optigate_hostname: 'optigate.home',
  optigate_address: '192.168.1.200',
};

const notice = (code: string, text: string, status = 200) =>
  HttpResponse.json({ notice: { code, text, params: {}, level: 'success' } }, { status });

/** Serves the list; records every write as [method path, body]. */
function serve() {
  const writes: [string, unknown][] = [];
  server.use(
    http.get('/api/v1/local-names', () => HttpResponse.json(listing)),
    http.post('/api/v1/local-names', async ({ request }) => {
      writes.push(['POST /local-names', await request.json()]);
      return notice('local_names.added', 'Added nas.home.', 201);
    }),
    http.delete('/api/v1/local-names/:id', ({ params }) => {
      writes.push([`DELETE /local-names/${String(params.id)}`, null]);
      return notice('local_names.deleted', 'Removed printer.home.');
    }),
  );
  return writes;
}

describe('HomeNamesSetting', () => {
  it("lists the names and says what OptiGate's own name answers", async () => {
    serve();
    renderPage(<HomeNamesSetting />);
    const table = await screen.findByRole('table', { name: 'Local DNS names' });
    expect(within(table).getByRole('row', { name: /printer\.home/ })).toHaveTextContent(
      '192.168.1.50',
    );
    expect(screen.getByText(/always answers with OptiGate's own address/)).toHaveTextContent(
      "optigate.home always answers with OptiGate's own address, 192.168.1.200.",
    );
  });

  it('adds a name and clears the form', async () => {
    const writes = serve();
    const user = userEvent.setup();
    renderPage(<HomeNamesSetting />);
    await screen.findByRole('table', { name: 'Local DNS names' });
    await user.type(screen.getByRole('textbox', { name: 'Name' }), 'nas.home');
    await user.type(
      screen.getByRole('textbox', { name: 'IPv4 address or host name' }),
      '192.168.1.60',
    );
    await user.click(screen.getByRole('button', { name: 'Add' }));
    await waitFor(() => {
      expect(writes).toEqual([
        ['POST /local-names', { name: 'nas.home', answer: '192.168.1.60', note: '' }],
      ]);
    });
    await waitFor(() => {
      expect(screen.getByRole('textbox', { name: 'Name' })).toHaveValue('');
    });
  });

  it('shows a refusal under the field it names', async () => {
    serve();
    server.use(
      http.post('/api/v1/local-names', () =>
        HttpResponse.json(
          {
            error: {
              code: 'local_names.duplicate',
              text: 'nas.home is already listed.',
              params: { name: 'nas.home' },
              field: 'name',
            },
          },
          { status: 409 },
        ),
      ),
    );
    const user = userEvent.setup();
    renderPage(<HomeNamesSetting />);
    await user.type(await screen.findByRole('textbox', { name: 'Name' }), 'nas.home');
    await user.type(
      screen.getByRole('textbox', { name: 'IPv4 address or host name' }),
      '192.168.1.60',
    );
    await user.click(screen.getByRole('button', { name: 'Add' }));
    expect(await screen.findByText('nas.home is already listed.')).toBeInTheDocument();
    expect(screen.getByRole('textbox', { name: 'Name' })).toHaveAttribute('aria-invalid', 'true');
  });

  it('removes a name after asking', async () => {
    const writes = serve();
    const user = userEvent.setup();
    renderPage(<HomeNamesSetting />);
    const table = await screen.findByRole('table', { name: 'Local DNS names' });
    await user.click(within(table).getByRole('button', { name: 'Remove' }));
    const dialog = await screen.findByRole('dialog');
    await user.click(within(dialog).getByRole('button', { name: 'Remove' }));
    await waitFor(() => {
      expect(writes).toEqual([['DELETE /local-names/1', null]]);
    });
  });
});
