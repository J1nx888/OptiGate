import { screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { renderPage } from '@/test/renderWithProviders';

import { AppLink } from './AppLink';

describe('AppLink', () => {
  it('is a router link to the path, query kept', () => {
    renderPage(<AppLink to="/allowlist/5?from=domain:2">Entry</AppLink>, { path: '/app-start' });
    // Router links are relative to the memory router (no /app basename here).
    expect(screen.getByRole('link', { name: 'Entry' })).toHaveAttribute(
      'href',
      '/allowlist/5?from=domain:2',
    );
  });
});
