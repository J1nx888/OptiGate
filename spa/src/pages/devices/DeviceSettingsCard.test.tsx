import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { expect, it } from 'vitest';

import type { DeviceDetail } from '@/api/endpoints/devices';
import { server } from '@/test/msw/server';
import { NewerAnswer } from '@/test/NewerAnswer';
import { renderPage } from '@/test/renderWithProviders';

import { DeviceSettingsCard } from './DeviceSettingsCard';

const PHONE = {
  device: { id: 1, label: 'Phone', bump_enabled: true, bypass_login: false },
  assignment: 'user:5',
  assignment_options: [{ id: 'user:5', label: 'Alex', kind: 'user' }],
} as unknown as DeviceDetail;

it('saves only what was changed, each time', async () => {
  const sent: unknown[] = [];
  server.use(
    http.patch('/api/v1/devices/1', async ({ request }) => {
      sent.push(await request.json());
      return HttpResponse.json({
        notice: { code: 'devices.update.done', text: 'Saved.', params: {}, level: 'success' },
      });
    }),
  );
  renderPage(<DeviceSettingsCard data={PHONE} />);
  const save = screen.getByRole('button', { name: /^Save/ });

  await userEvent.type(screen.getByRole('textbox', { name: 'Name' }), ' 2');
  await userEvent.click(save);
  await waitFor(() => {
    expect(sent).toEqual([{ label: 'Phone 2' }]);
  });
  await waitFor(() => {
    expect(save).toBeEnabled();
  });

  await userEvent.click(screen.getAllByRole('checkbox')[1] ?? save);
  await userEvent.click(save);
  await waitFor(() => {
    expect(sent).toEqual([{ label: 'Phone 2' }, { bypass_login: true }]);
  });
});

it('a newer answer shows in what was not touched, and the text being typed stays', async () => {
  const newer = { ...PHONE, device: { ...PHONE.device, bypass_login: true } };
  renderPage(
    <NewerAnswer first={PHONE} next={newer}>
      {(data) => <DeviceSettingsCard data={data} />}
    </NewerAnswer>,
  );
  const name = screen.getByRole('textbox', { name: 'Name' });
  await userEvent.type(name, ' 2');
  await userEvent.click(screen.getByRole('button', { name: 'newer answer' }));

  expect(screen.getAllByRole('checkbox')[1]).toBeChecked();
  expect(name).toBeInTheDocument();
  expect(name).toHaveValue('Phone 2');
});
