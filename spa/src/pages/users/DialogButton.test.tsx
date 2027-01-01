import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { useState } from 'react';
import { expect, it } from 'vitest';

import { useUnsavedText } from '@/components/unsavedText';
import { renderPage } from '@/test/renderWithProviders';

import { DialogButton } from './DialogButton';

function Message() {
  const [text, setText] = useState('');
  useUnsavedText(text !== '');
  return (
    <input
      aria-label="Message"
      value={text}
      onChange={(e) => {
        setText(e.target.value);
      }}
    />
  );
}

async function openDialog() {
  renderPage(
    <DialogButton label="Send a message">
      <Message />
    </DialogButton>,
  );
  await userEvent.click(screen.getByRole('button', { name: 'Send a message' }));
  return screen.findByRole('textbox', { name: 'Message' });
}

const gone = () =>
  waitFor(() => {
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

it('closes at once when nothing was typed', async () => {
  await openDialog();
  await userEvent.keyboard('{Escape}');
  await gone();
});

it('asks before it closes on typed text, and keeps it for "Keep typing"', async () => {
  const field = await openDialog();
  await userEvent.type(field, 'Dinner');

  await userEvent.keyboard('{Escape}');
  await userEvent.click(await screen.findByRole('button', { name: 'Keep typing' }));
  expect(await screen.findByRole('textbox', { name: 'Message' })).toHaveValue('Dinner');

  await userEvent.click(screen.getByRole('button', { name: 'Close' }));
  await userEvent.click(await screen.findByRole('button', { name: 'Discard' }));
  await gone();
});
