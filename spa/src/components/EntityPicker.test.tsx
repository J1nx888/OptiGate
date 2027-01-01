import { screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { renderPage } from '@/test/renderWithProviders';

import { EntityPicker } from './EntityPicker';

describe('EntityPicker', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('lists two devices with one name once each, whatever is typed', async () => {
    const complaints = vi.spyOn(console, 'error').mockImplementation(() => undefined);
    renderPage(
      <EntityPicker
        label="Device"
        options={[
          { id: 1, label: 'Laptop' },
          { id: 2, label: 'Tablet' },
          { id: 3, label: 'Tablet' },
          { id: 4, label: 'Phone' },
        ]}
        value={null}
        onChange={vi.fn()}
      />,
    );
    const field = screen.getByRole('combobox', { name: 'Device' });
    const names = () =>
      within(screen.getByRole('listbox'))
        .getAllByRole('option')
        .map((option) => option.textContent);

    await userEvent.type(field, 'tab');
    expect(names()).toEqual(['Tablet', 'Tablet']);
    await userEvent.clear(field);
    expect(names()).toEqual(['Laptop', 'Tablet', 'Tablet', 'Phone']);
    await userEvent.type(field, 'lap');
    expect(names()).toEqual(['Laptop']);
    expect(complaints).not.toHaveBeenCalled();
  });
});
