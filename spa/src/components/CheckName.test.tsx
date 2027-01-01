import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { describe, expect, it, vi } from 'vitest';

import type { DnsExplanation } from '@/api/endpoints/dnsExplain';
import type { EntityLookups } from '@/api/endpoints/lookups';
import { server } from '@/test/msw/server';
import { renderPage } from '@/test/renderWithProviders';

import { CheckName, CheckNameDialog } from './CheckName';

const lookups: EntityLookups = {
  users: [],
  groups: [],
  devices: [{ id: 7, label: 'Phone', mac_address: 'aa:bb:cc:dd:ee:07' }],
};

const blocked: DnsExplanation['decision'] = {
  kind: 'block',
  step: 6,
  reason: 'dns_hard_deny',
  block_page: true,
  category: null,
  list: null,
  address: null,
  target: null,
  records: [],
};

const explanation = (over: Partial<DnsExplanation> = {}): DnsExplanation => ({
  name: 'crunchyroll.com',
  qtype: 'A',
  client: { ip: '192.168.1.10', unknown: false, device_id: 7, device_name: 'Phone' },
  policy_version: '1'.repeat(64),
  decision: blocked,
  items: [
    {
      role: 'decided',
      source: 'rule',
      rule: 0,
      action: 'deny',
      feature: 'domains',
      match: { kind: 'suffix', value: 'crunchyroll.com' },
      report: 'dns_hard_deny',
      block_page: true,
      qtypes: null,
    },
  ],
  truncated: 0,
  ...over,
});

/** Serves the devices and one answer for every check; returns the query strings checked. */
function serveExplain(answer: DnsExplanation | (() => Response)) {
  const seen: string[] = [];
  server.use(
    http.get('/api/v1/lookups/entities', () => HttpResponse.json(lookups)),
    http.get('/api/v1/dns/explain', ({ request }) => {
      seen.push(new URL(request.url).searchParams.toString());
      return typeof answer === 'function' ? answer() : HttpResponse.json(answer);
    }),
  );
  return seen;
}

describe('Check a name', () => {
  it('checks a name for a device and shows the rule that decided it', async () => {
    const seen = serveExplain(explanation());
    const user = userEvent.setup();
    renderPage(<CheckName start={null} />);
    const form = screen.getByRole('form', { name: 'Check a name' });
    expect(within(form).getByRole('button', { name: 'Check' })).toBeDisabled();
    await user.type(within(form).getByRole('textbox', { name: 'Name' }), 'crunchyroll.com');
    await user.click(within(form).getByRole('combobox', { name: 'Asked by' }));
    await user.click(await screen.findByRole('option', { name: 'Phone' }));
    await user.click(within(form).getByRole('button', { name: 'Check' }));
    const result = await screen.findByRole('region', { name: 'Check result' });
    expect(seen).toEqual(['name=crunchyroll.com&qtype=A&device=7']);
    expect(within(result).getByRole('heading', { name: 'Blocked' })).toBeInTheDocument();
    expect(result).toHaveTextContent('A rule or category that always blocks matched.');
    expect(result).toHaveTextContent("Web pages show OptiGate's block page.");
    expect(result).toHaveTextContent('Checked for Phone (192.168.1.10), query type A.');
    expect(result).toHaveTextContent(
      "Decided by Rules > Sites (this device isn't allowed the site): crunchyroll.com and its subdomains",
    );
    expect(result).not.toHaveTextContent('This checks the name.');
  });

  it('shows the list lines behind a filter-list rule, or why they are missing', async () => {
    const household = { id: 1, name: 'Household ads' };
    serveExplain(
      explanation({
        name: 'ads.example',
        decision: {
          ...blocked,
          step: 11,
          reason: 'dns_native_filter_deny',
          block_page: false,
          list: household,
        },
        items: [
          {
            role: 'decided',
            source: 'list_entry',
            list: household,
            version: 9,
            entry: 'ads.example',
            flags: { exact: false, allow: false, important: true, badfilter: false },
            lines: [{ number: 2, text: '||ads.example^$important' }],
            lines_status: 'found',
          },
          {
            role: 'also',
            source: 'list_line',
            list: household,
            version: 9,
            line: 4,
            text: '(?i)^ads\\.example\\.?$',
            options: [],
            lines: [],
            lines_status: 'found',
          },
          {
            role: 'overruled',
            source: 'list_line',
            list: { id: 2, name: null },
            version: 4,
            line: 3,
            text: '(?i)^ads\\.example$',
            options: [],
            lines: [],
            lines_status: 'changed',
          },
        ],
        truncated: 2,
      }),
    );
    const user = userEvent.setup();
    renderPage(<CheckName start={null} />);
    await user.type(screen.getByRole('textbox', { name: 'Name' }), 'ads.example');
    await user.click(screen.getByRole('button', { name: 'Check' }));
    const result = await screen.findByRole('region', { name: 'Check result' });
    expect(result).toHaveTextContent('The filter lists decided.');
    expect(result).not.toHaveTextContent("Web pages show OptiGate's block page.");
    const [decided, notes] = within(result).getAllByRole('list');
    expect(
      within(result)
        .getAllByRole('heading', { level: 4 })
        .map((h) => h.textContent),
    ).toEqual(['What decided', 'What else matched']);
    expect(decided).toHaveTextContent('Decided by filter list Household ads: ads.example');
    expect(decided).toHaveTextContent('Line 2: ||ads.example^$important');
    expect(decided).toHaveTextContent(
      "Also filter list Household ads: the pattern (?i)^ads\\.example\\.?$The list's text has no line for this rule.",
    );
    expect(notes).toHaveTextContent(
      'Matched, but a stronger rule won: filter list #2: the pattern (?i)^ads\\.example$',
    );
    expect(result).toHaveTextContent('The list changed since the DNS server loaded it');
    expect(result).toHaveTextContent("2 more matches aren't shown.");
  });

  it('checks an address, then a device OptiGate does not know, for the type chosen', async () => {
    const seen = serveExplain(
      explanation({
        qtype: 'AAAA',
        client: { ip: null, unknown: true, device_id: null, device_name: null },
        decision: { ...blocked, kind: 'allow', step: 13, reason: null, block_page: false },
        items: [],
      }),
    );
    const user = userEvent.setup();
    renderPage(<CheckName start={null} />);
    await user.type(screen.getByRole('textbox', { name: 'Name' }), 'https://Example.com/watch');
    await user.click(screen.getByRole('combobox', { name: 'Type' }));
    await user.click(screen.getByRole('option', { name: 'AAAA' }));
    await user.click(screen.getByRole('combobox', { name: 'Asked by' }));
    await user.click(await screen.findByRole('option', { name: 'An IPv4 address' }));
    expect(screen.getByRole('button', { name: 'Check' })).toBeDisabled();
    await user.type(screen.getByRole('textbox', { name: 'IPv4 address' }), '192.168.1.50');
    await user.click(screen.getByRole('button', { name: 'Check' }));
    await screen.findByRole('region', { name: 'Check result' });
    await user.click(screen.getByRole('combobox', { name: 'Asked by' }));
    await user.click(screen.getByRole('option', { name: "A device OptiGate doesn't know" }));
    await user.click(screen.getByRole('button', { name: 'Check' }));
    await waitFor(() => {
      expect(seen).toEqual([
        'name=https%3A%2F%2FExample.com%2Fwatch&qtype=AAAA&client=192.168.1.50',
        'name=https%3A%2F%2FExample.com%2Fwatch&qtype=AAAA&client=unknown',
      ]);
    });
    const result = await screen.findByRole('region', { name: 'Check result' });
    expect(result).toHaveTextContent(
      "Checked for a device OptiGate doesn't know, query type AAAA: only the rules for every device apply.",
    );
    expect(result).toHaveTextContent('This checks the name.');
  });

  it("shows the server's reason when a check fails", async () => {
    serveExplain(() =>
      HttpResponse.json(
        {
          error: {
            code: 'dns.explain.device_offline',
            text: 'server text',
            params: { name: 'Phone' },
            field: 'device',
          },
        },
        { status: 409 },
      ),
    );
    const user = userEvent.setup();
    renderPage(<CheckName start={null} />);
    await user.type(screen.getByRole('textbox', { name: 'Name' }), 'example.com');
    await user.click(screen.getByRole('combobox', { name: 'Asked by' }));
    await user.click(await screen.findByRole('option', { name: 'Phone' }));
    await user.click(screen.getByRole('button', { name: 'Check' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Phone has no address right now. Check it as an unknown device instead.',
    );
  });

  it("the dialog checks a Activity row's name for its device as it opens", async () => {
    const seen = serveExplain(
      explanation({
        name: 'blocked.example',
        client: { ip: '192.168.1.60', unknown: false, device_id: 9, device_name: 'Old phone' },
      }),
    );
    const onClose = vi.fn();
    const user = userEvent.setup();
    renderPage(
      <CheckNameDialog
        start={{ name: 'blocked.example', who: { device: 9 }, deviceName: 'Old phone' }}
        onClose={onClose}
      />,
    );
    const dialog = await screen.findByRole('dialog', { name: 'Check a name' });
    await within(dialog).findByRole('region', { name: 'Check result' });
    expect(seen).toEqual(['name=blocked.example&qtype=A&device=9']);
    expect(within(dialog).getByRole('textbox', { name: 'Name' })).toHaveValue('blocked.example');
    expect(within(dialog).getByRole('combobox', { name: 'Asked by' })).toHaveTextContent(
      'Old phone',
    );
    await user.click(within(dialog).getByRole('button', { name: 'Close' }));
    expect(onClose).toHaveBeenCalledOnce();
  });

  it("the dialog checks a row without a device for the row's address", async () => {
    const seen = serveExplain(
      explanation({
        name: 'blocked.example',
        client: { ip: '192.168.1.70', unknown: false, device_id: null, device_name: null },
      }),
    );
    renderPage(
      <CheckNameDialog
        start={{ name: 'blocked.example', who: { client: '192.168.1.70' }, deviceName: null }}
        onClose={vi.fn()}
      />,
    );
    const dialog = await screen.findByRole('dialog', { name: 'Check a name' });
    await within(dialog).findByRole('region', { name: 'Check result' });
    expect(seen).toEqual(['name=blocked.example&qtype=A&client=192.168.1.70']);
    expect(within(dialog).getByRole('combobox', { name: 'Asked by' })).toHaveTextContent(
      'An IPv4 address',
    );
    expect(within(dialog).getByRole('textbox', { name: 'IPv4 address' })).toHaveValue(
      '192.168.1.70',
    );
  });

  it('shows a custom answer, and names the list that cancelled a rule', async () => {
    serveExplain(
      explanation({
        name: 'nas.example',
        decision: {
          ...blocked,
          kind: 'rewrite',
          step: 11,
          reason: 'dns_filter_rewrite',
          block_page: false,
          list: { id: 1, name: 'Mine' },
          records: ['A 192.168.1.60'],
        },
        items: [
          {
            role: 'cancelled',
            source: 'list_entry',
            list: { id: 3, name: 'Big list' },
            by_list: { id: 2, name: 'Unbreak' },
            version: 4,
            entry: 'nas.example',
            flags: { exact: false, allow: false, important: false, badfilter: false },
            lines: [],
            lines_status: 'found',
          },
        ],
      }),
    );
    const user = userEvent.setup();
    renderPage(<CheckName start={null} />);
    const form = screen.getByRole('form', { name: 'Check a name' });
    await user.type(within(form).getByRole('textbox', { name: 'Name' }), 'nas.example');
    await user.click(within(form).getByRole('combobox', { name: 'Asked by' }));
    await user.click(await screen.findByRole('option', { name: 'Phone' }));
    await user.click(within(form).getByRole('button', { name: 'Check' }));

    const result = await screen.findByRole('region', { name: 'Check result' });
    expect(
      within(result).getByRole('heading', { name: "Answered with a filter list's custom answer" }),
    ).toBeInTheDocument();
    expect(result).toHaveTextContent('Answer: A 192.168.1.60');
    expect(result).toHaveTextContent("Turned off by another list's $badfilter:");
    expect(result).toHaveTextContent('(by Unbreak)');
  });

  it('describes a list rule with options by its name and what its options do', async () => {
    serveExplain(
      explanation({
        name: 'nas.example',
        decision: { ...blocked, kind: 'allow', step: 13, reason: null, block_page: false },
        items: [
          {
            role: 'out_of_scope',
            source: 'list_line',
            list: { id: 3, name: 'Shared list' },
            version: 4,
            line: 2,
            text: 'nas.example',
            options: ['client', 'rewrite'],
            lines: [{ number: 5, text: "||nas.example^$client='Phone',dnsrewrite=192.168.1.62" }],
            lines_status: 'found',
          },
        ],
      }),
    );
    const user = userEvent.setup();
    renderPage(<CheckName start={null} />);
    await user.type(screen.getByRole('textbox', { name: 'Name' }), 'nas.example');
    await user.click(screen.getByRole('button', { name: 'Check' }));

    const result = await screen.findByRole('region', { name: 'Check result' });
    expect(result).toHaveTextContent(
      'filter list Shared list: a rule for nas.example with options: only some devices, a custom answer',
    );
    expect(result).toHaveTextContent(
      "Line 5: ||nas.example^$client='Phone',dnsrewrite=192.168.1.62",
    );
  });
});
