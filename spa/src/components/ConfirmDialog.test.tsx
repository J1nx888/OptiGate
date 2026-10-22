import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';

import { useConfirm } from '@/hooks/useConfirm';
import { renderPage } from '@/test/renderWithProviders';

let lastResult: boolean | undefined;

function Asker() {
  const confirm = useConfirm();
  return (
    <button
      type="button"
      onClick={async () => {
        lastResult = await confirm({ body: 'Delete 2 users?', confirmLabel: 'Delete' });
      }}
    >
      Ask
    </button>
  );
}

describe('useConfirm + ConfirmDialog', () => {
  it('resolves true on confirm', async () => {
    lastResult = undefined;
    renderPage(<Asker />);
    await userEvent.click(screen.getByRole('button', { name: 'Ask' }));
    expect(await screen.findByRole('dialog', { name: 'Are you sure?' })).toHaveTextContent(
      'Delete 2 users?',
    );
    await userEvent.click(screen.getByRole('button', { name: 'Delete' }));
    expect(lastResult).toBe(true);
  });

  it('resolves false on cancel and on Escape', async () => {
    lastResult = undefined;
    renderPage(<Asker />);
    await userEvent.click(screen.getByRole('button', { name: 'Ask' }));
    await userEvent.click(await screen.findByRole('button', { name: 'Cancel' }));
    expect(lastResult).toBe(false);

    lastResult = undefined;
    // The page is aria-hidden until the closing dialog's transition ends.
    await userEvent.click(await screen.findByRole('button', { name: 'Ask' }));
    await screen.findByRole('dialog');
    await userEvent.keyboard('{Escape}');
    expect(lastResult).toBe(false);
  });
});
