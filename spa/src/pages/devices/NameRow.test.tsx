import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { expect, it } from 'vitest';

import type { DeviceDetail } from '@/api/endpoints/devices';
import { NewerAnswer } from '@/test/NewerAnswer';
import { renderPage } from '@/test/renderWithProviders';

import { NameRow } from './NameRow';

const named = (label: string, online = false) =>
  ({ device: { id: 1, label, online } }) as unknown as DeviceDetail;

async function openAndType(next: DeviceDetail) {
  renderPage(
    <NewerAnswer first={named('Phone')} next={next}>
      {(data) => <NameRow data={data} />}
    </NewerAnswer>,
  );
  await userEvent.click(screen.getByRole('button', { name: /^Change/ }));
  const name = screen.getByRole('textbox', { name: 'Name' });
  await userEvent.type(name, ' 2');
  await userEvent.click(screen.getByRole('button', { name: 'newer answer' }));
  return name;
}

it('shows a name changed elsewhere', async () => {
  expect(await openAndType(named('Tablet'))).toHaveValue('Tablet');
});

it('keeps what is typed while only something else changes', async () => {
  expect(await openAndType(named('Phone', true))).toHaveValue('Phone 2');
});
