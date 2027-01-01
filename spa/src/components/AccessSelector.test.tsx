import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { useState } from 'react';
import { describe, expect, it, vi } from 'vitest';

import type { AccessSelection } from '@/api/types';
import { server } from '@/test/msw/server';
import { renderPage } from '@/test/renderWithProviders';

import { AccessSelector } from './AccessSelector';
import { EMPTY_ACCESS } from './accessSelection';

function Harness({
  onChange,
  everyoneOnly,
}: {
  onChange: (v: AccessSelection) => void;
  everyoneOnly?: boolean;
}) {
  const [value, setValue] = useState(EMPTY_ACCESS);
  return (
    <AccessSelector
      variant="allow"
      everyoneOnly={everyoneOnly}
      value={value}
      onChange={(next) => {
        onChange(next);
        setValue(next);
      }}
    />
  );
}

describe('AccessSelector', () => {
  it('picking a user adds a chip and reports its id', async () => {
    server.use(
      http.get('/api/v1/lookups/entities', () =>
        HttpResponse.json({
          users: [
            { id: 3, label: 'Alex', username: 'alex' },
            { id: 4, label: 'Sam', username: 'sam' },
          ],
          groups: [],
          devices: [],
        }),
      ),
    );
    const onChange = vi.fn<(v: AccessSelection) => void>();
    renderPage(<Harness onChange={onChange} />);
    await userEvent.type(screen.getByLabelText('Children'), 'Al');
    await userEvent.click(await screen.findByRole('option', { name: 'Alex' }));
    expect(onChange).toHaveBeenLastCalledWith({ ...EMPTY_ACCESS, user_ids: [3] });
    expect(screen.getByRole('button', { name: 'Alex' })).toBeInTheDocument(); // the chip
  });

  it('the Everyone checkbox toggles is_global', async () => {
    const onChange = vi.fn<(v: AccessSelection) => void>();
    renderPage(<Harness onChange={onChange} />);
    await userEvent.click(screen.getByRole('checkbox', { name: 'Everyone' }));
    expect(onChange).toHaveBeenLastCalledWith({ ...EMPTY_ACCESS, is_global: true });
  });

  it('everyoneOnly hides the pickers', () => {
    renderPage(<Harness onChange={vi.fn()} everyoneOnly />);
    expect(screen.getByRole('checkbox', { name: 'Everyone' })).toBeInTheDocument();
    expect(screen.queryByLabelText('Children')).not.toBeInTheDocument();
  });
});
