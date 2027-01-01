import { useQuery } from '@tanstack/react-query';
import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { expect, it } from 'vitest';

import { api } from '@/api/client';
import { server } from '@/test/msw/server';
import { renderPage } from '@/test/renderWithProviders';

import { QueryState } from './QueryState';

function NotePage() {
  const query = useQuery({
    queryKey: ['note'],
    queryFn: async () => (await api.get<{ name: string }>('/note')).data,
    retry: false,
  });
  return (
    <>
      <button onClick={() => void query.refetch()}>Refresh</button>
      <QueryState query={query}>{(data) => <input aria-label={data.name} />}</QueryState>
    </>
  );
}

const answers = (name: string) => {
  server.use(http.get('/api/v1/note', () => HttpResponse.json({ name })));
};
const fails = () => {
  server.use(
    http.get('/api/v1/note', () =>
      HttpResponse.json(
        { error: { code: 'x', text: 'The box is restarting.', params: {} } },
        { status: 503 },
      ),
    ),
  );
};

it('keeps the page and what was typed in it when a refresh fails, under the error', async () => {
  answers('A note');
  renderPage(<NotePage />);
  await userEvent.type(await screen.findByRole('textbox', { name: 'A note' }), 'Not yet');

  fails();
  await userEvent.click(screen.getByRole('button', { name: 'Refresh' }));
  expect(await screen.findByRole('alert')).toBeInTheDocument();
  expect(screen.getByRole('textbox', { name: 'A note' })).toHaveValue('Not yet');

  answers('A note');
  await userEvent.click(screen.getByRole('button', { name: 'Retry' }));
  await expect.poll(() => screen.queryByRole('alert')).toBeNull();
  expect(screen.getByRole('textbox', { name: 'A note' })).toHaveValue('Not yet');
});

it('shows only the error when nothing was ever loaded', async () => {
  fails();
  renderPage(<NotePage />);
  expect(await screen.findByRole('alert')).toBeInTheDocument();
  expect(screen.queryByRole('textbox')).not.toBeInTheDocument();
});
