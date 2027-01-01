import { screen } from '@testing-library/react';
import { type Location, useLocation } from 'react-router';
import { describe, expect, it } from 'vitest';

import { renderPage } from '@/test/renderWithProviders';

import { IntegrationPage } from './IntegrationPage';
import type { PageText } from './text';

const text: PageText = (key) => key;

/** Shows where the page's own redirect left the address. */
function Address() {
  const { search, hash, state } = useLocation() as Location<unknown>;
  return <p>{`${search}${hash} ${String(state)}`}</p>;
}

function TestPage() {
  return (
    <>
      <Address />
      <IntegrationPage
        text={text}
        enabled
        requests={0}
        addForm={() => null}
        tabs={{ waiting: null, approved: null, children: null, setup: null }}
      />
    </>
  );
}

describe('IntegrationPage', () => {
  it('keeps the rest of the address and where the parent came from when it names its first part', async () => {
    const { router } = renderPage(<TestPage />, { path: '/start', pattern: '*' });
    await router.navigate('/integrations/any?from=home#part', { state: 'from-a-link' });
    expect(await screen.findByText('?from=home&tab=approved#part from-a-link')).toBeInTheDocument();
  });
});
