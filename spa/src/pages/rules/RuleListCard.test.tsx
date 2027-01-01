import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { act } from 'react';
import { expect, it } from 'vitest';

import { PageTabs } from '@/components/PageTabs';
import { renderPage } from '@/test/renderWithProviders';

import { RuleListCard } from './RuleListCard';

it('turns the Add button into Cancel while its form is open', async () => {
  renderPage(
    <RuleListCard
      title="Sites"
      addLabel="Add a site"
      addForm={(close) => (
        <>
          <input aria-label="Site" />
          <button onClick={close}>Add site</button>
        </>
      )}
    >
      The list
    </RuleListCard>,
  );
  await userEvent.click(screen.getByRole('button', { name: 'Add a site' }));
  expect(screen.queryByRole('button', { name: 'Add a site' })).not.toBeInTheDocument();
  expect(screen.getByRole('button', { name: 'Cancel' })).toHaveAttribute('aria-expanded', 'true');

  await userEvent.click(screen.getByRole('button', { name: 'Add site' }));
  expect(await screen.findByRole('button', { name: 'Add a site' })).toBeInTheDocument();
});

it('folds its form away, empty, when what it saves is done after a change of tab', async () => {
  let done: () => void = () => undefined;
  renderPage(
    <PageTabs
      label="Rules"
      tabs={[
        {
          id: 'sites',
          label: 'Sites',
          content: (
            <RuleListCard
              title="All sites"
              addLabel="Add a site"
              addForm={(close) => {
                done = close;
                return <input aria-label="Site" />;
              }}
            >
              The list
            </RuleListCard>
          ),
        },
        { id: 'filters', label: 'Filters', content: 'The filters' },
      ]}
    />,
  );
  await userEvent.click(screen.getByRole('button', { name: 'Add a site' }));
  await userEvent.type(screen.getByRole('textbox', { name: 'Site' }), 'games.example');

  await userEvent.click(screen.getByRole('tab', { name: 'Filters' }));
  act(() => {
    done();
  });
  await userEvent.click(screen.getByRole('tab', { name: 'Sites' }));

  await waitFor(() => {
    expect(screen.queryByRole('textbox', { name: 'Site' })).not.toBeInTheDocument();
  });
  await userEvent.click(screen.getByRole('button', { name: 'Add a site' }));
  expect(screen.getByRole('textbox', { name: 'Site' })).toHaveValue('');
});
