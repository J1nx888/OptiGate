import { act, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { beforeEach, describe, expect, it } from 'vitest';

import type { LocalRules, RulesCheck } from '@/api/endpoints/filterLists';
import { useNoticeStore } from '@/stores/noticeStore';
import { unfoldAll } from '@/pages/rules/testFolds';
import { server } from '@/test/msw/server';
import { renderPage } from '@/test/renderWithProviders';

import { CustomRulesCard } from './CustomRulesCard';

const CUSTOM: LocalRules = {
  id: 7,
  name: 'Custom rules',
  builtin: true,
  enabled: true,
  allowlist: false,
  rules_text: '||mine.example^',
  rules: 1,
};

const IMPORTED: LocalRules = {
  id: 9,
  name: 'Imported rules',
  builtin: false,
  enabled: false,
  allowlist: false,
  rules_text: "||tv.example^$client='Living room TV'",
  rules: 2,
};

const CHECK: RulesCheck = {
  lines: 3,
  rules: 1,
  skipped: 1,
  skipped_by: { unknown_client: 1 },
  excluded: 1,
  diagnostics: [
    { number: 2, text: '||kid.example^$client=Nobody', reason: 'unknown_client' },
    { number: 3, text: '||left-out.example^', reason: 'excluded' },
  ],
  diagnostics_total: 2,
};

/** Serves the lists, answers a check with CHECK and a save with its notice; records every write. */
function serve(items: LocalRules[] = [CUSTOM], maxKib = 2048) {
  const writes: [string, unknown][] = [];
  server.use(
    http.get('/api/v1/filter-lists', () =>
      HttpResponse.json({ items: [], update_requested_at: null, rewrite_scope: 'own' }),
    ),
    http.get('/api/v1/filter-lists/rules', () =>
      HttpResponse.json({ items, max_kib: maxKib, max_lines: 50000 }),
    ),
    http.post('/api/v1/filter-lists/rules/check', async ({ request }) => {
      writes.push(['POST /filter-lists/rules/check', await request.json()]);
      return HttpResponse.json(CHECK);
    }),
    http.put('/api/v1/filter-lists/:id/rules', async ({ request, params }) => {
      writes.push([`PUT /filter-lists/${String(params.id)}/rules`, await request.json()]);
      return HttpResponse.json({
        notice: {
          code: 'filter_lists.rules.saved',
          text: 'Saved Custom rules.',
          params: { name: 'Custom rules' },
          level: 'success',
        },
        check: CHECK,
      });
    }),
  );
  return writes;
}

beforeEach(unfoldAll);

describe('CustomRulesCard', () => {
  it('opens the household Custom rules list, with no list choice when it is the only one', async () => {
    serve();
    renderPage(<CustomRulesCard />);

    const box = await screen.findByRole('textbox', { name: 'Rules in Custom rules' });

    expect(box).toHaveValue('||mine.example^');
    expect(screen.queryByRole('combobox', { name: 'List' })).not.toBeInTheDocument();
    expect(screen.getByText('At most 2,048 KiB and 50,000 lines.')).toBeInTheDocument();
  });

  it.each([
    ['no rules', [{ ...CUSTOM, rules_text: '', rules: 0 }], 'None yet'],
    ['a rule', [CUSTOM], '1 rule, for advanced use'],
    ['rules in a list turned off', [IMPORTED], '2 rules, turned off'],
    ['some in a list turned off', [CUSTOM, IMPORTED], '1 rule, and 2 more turned off'],
  ])('folded, with %s', async (_case, items, words) => {
    serve(items);
    renderPage(<CustomRulesCard />);
    const header = await screen.findByRole('button', { name: /^Your own rules/ });
    await waitFor(() => {
      expect(header).toHaveTextContent(new RegExp(`^Your own rules${words}$`));
    });
  });

  it('counts the first rule as soon as it is saved, before the controller has', async () => {
    let stored: LocalRules = { ...CUSTOM, rules_text: '', rules: 0 };
    serve();
    server.use(
      http.get('/api/v1/filter-lists', () =>
        HttpResponse.json({
          items: [
            {
              ...CUSTOM,
              url: null,
              local: true,
              rule_count: 0,
              skipped_count: 0,
              skipped_by: {},
              excluded_count: 0,
              last_synced_at: null,
              last_error: null,
            },
          ],
          update_requested_at: null,
          rewrite_scope: 'own',
        }),
      ),
      http.get('/api/v1/filter-lists/rules', () =>
        HttpResponse.json({ items: [stored], max_kib: 2048, max_lines: 50000 }),
      ),
      http.put('/api/v1/filter-lists/:id/rules', () => {
        stored = CUSTOM;
        return HttpResponse.json({
          notice: {
            code: 'filter_lists.rules.saved',
            text: 'Saved Custom rules.',
            params: { name: 'Custom rules' },
            level: 'success',
          },
          check: CHECK,
        });
      }),
    );
    const user = userEvent.setup();
    renderPage(<CustomRulesCard />);
    const header = await screen.findByRole('button', { name: /^Your own rules/ });
    await waitFor(() => {
      expect(header).toHaveTextContent('None yet');
    });
    await user.type(
      await screen.findByRole('textbox', { name: 'Rules in Custom rules' }),
      '||mine.example^',
    );
    await user.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => {
      expect(header).toHaveTextContent('1 rule, for advanced use');
    });
  });

  it('check sends the text and lists each line the DNS server will not apply, with its reason', async () => {
    const writes = serve();
    const user = userEvent.setup();
    renderPage(<CustomRulesCard />);
    const box = await screen.findByRole('textbox', { name: 'Rules in Custom rules' });
    await user.clear(box);
    await user.type(box, '||a.example^');

    await user.click(screen.getByRole('button', { name: 'Check' }));

    const table = within(
      await screen.findByRole('table', { name: "Lines the DNS server won't apply" }),
    );
    expect(writes).toEqual([
      ['POST /filter-lists/rules/check', { list_id: 7, rules_text: '||a.example^' }],
    ]);
    expect(
      screen.getByText(
        "Rules the DNS server applies: 1. Lines it can't apply: 1. Lines left out by !#if conditions: 1.",
      ),
    ).toBeInTheDocument();
    const second = within(
      table.getByText('||kid.example^$client=Nobody').closest('tr') as HTMLElement,
    );
    expect(second.getByText('2')).toBeInTheDocument();
    expect(table.getAllByRole('row')).toHaveLength(3);
  });

  it('save stores the text, shows the notice and the check of the stored text', async () => {
    const writes = serve();
    const user = userEvent.setup();
    renderPage(<CustomRulesCard />);
    const box = await screen.findByRole('textbox', { name: 'Rules in Custom rules' });
    await user.type(box, '{enter}||b.example^');

    await user.click(screen.getByRole('button', { name: 'Save' }));

    await screen.findByRole('table', { name: "Lines the DNS server won't apply" });
    expect(writes).toEqual([
      ['PUT /filter-lists/7/rules', { rules_text: '||mine.example^\n||b.example^' }],
    ]);
    expect(useNoticeStore.getState().queue[0]?.code).toBe('filter_lists.rules.saved');
  });

  it('a text over the bounds is refused on the field', async () => {
    const writes = serve([CUSTOM], 1);
    const user = userEvent.setup();
    renderPage(<CustomRulesCard />);
    const box = await screen.findByRole('textbox', { name: 'Rules in Custom rules' });
    await user.click(box);
    await user.paste('x'.repeat(1100));

    await user.click(screen.getByRole('button', { name: 'Save' }));

    expect(await screen.findByText('These rules are too long: at most 1 KiB.')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Check' }));
    expect(writes).toEqual([]);
  });

  it('with two lists the list choice switches the edited list, and a list turned off says so', async () => {
    serve([CUSTOM, IMPORTED]);
    const user = userEvent.setup();
    renderPage(<CustomRulesCard />);
    await screen.findByRole('textbox', { name: 'Rules in Custom rules' });
    expect(screen.queryByText(/is turned off under Ads and trackers/)).not.toBeInTheDocument();

    await user.click(screen.getByRole('combobox', { name: 'List' }));
    await user.click(await screen.findByRole('option', { name: 'Imported rules' }));

    const box = await screen.findByRole('textbox', { name: 'Rules in Imported rules' });
    await waitFor(() => {
      expect(box).toHaveValue("||tv.example^$client='Living room TV'");
    });
    expect(
      screen.getByText(
        "Imported rules is turned off under Ads and trackers, so its rules don't apply until it is turned on.",
      ),
    ).toBeInTheDocument();
  });

  it('shows rules saved elsewhere meanwhile, but never drops text being typed', async () => {
    serve();
    const { queryClient } = renderPage(<CustomRulesCard />);
    const box = await screen.findByRole('textbox', { name: /Custom rules/ });
    const answer = async (rules_text: string) => {
      serve([{ ...CUSTOM, rules_text }]);
      await act(() => queryClient.invalidateQueries());
    };

    await answer('||newer.example^');
    await waitFor(() => {
      expect(box).toHaveValue('||newer.example^');
    });

    await userEvent.type(box, 'x');
    await answer('||newest.example^');
    expect(box).toHaveValue('||newer.example^x');

    await userEvent.click(screen.getByRole('button', { name: /^Save/ }));
    await screen.findByText('Saved Custom rules.');
    await answer('||after-the-save.example^');
    await waitFor(() => {
      expect(box).toHaveValue('||after-the-save.example^');
    });
  });
});
