import { act, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';

import { meta } from '@/test/msw/handlers';
import { server } from '@/test/msw/server';
import type { IntegrationTab } from '@/pages/integrations/layout/tabs';
import { renderPage } from '@/test/renderWithProviders';

import type { KindleBook, KindlePerson, KindleRequest, KindleView } from './api';
import { KindlePage } from './KindlePage';

const BASE = '/api/v1/integrations/kindle';
const A = 'B0TESTBK0E';
const B = 'B0TESTBK1W';
const LINK = `https://www.amazon.com/Treasure-Island/dp/${A}`;

const ok = (code: string) =>
  HttpResponse.json({ notice: { code, text: 'OK', params: {}, level: 'success' } });

const AVA: KindlePerson = {
  id: 1,
  display_name: 'Ava',
  enabled: true,
  approved_books: 1,
  devices: [{ id: 5, label: 'Laptop', bump_eligible: true }],
};
const BEN: KindlePerson = {
  ...AVA,
  id: 2,
  display_name: 'Ben',
  approved_books: 2,
  devices: [{ id: 6, label: 'Tablet', bump_eligible: false }],
};
const CHLOE: KindlePerson = {
  ...AVA,
  id: 3,
  display_name: 'Chloe',
  enabled: false,
  devices: [{ id: 7, label: 'Phone', bump_eligible: false }],
};

const TITLED: KindleBook = {
  asin: A,
  title: 'Alice in Wonderland',
  people: [
    { id: 1, display_name: 'Ava' },
    { id: 2, display_name: 'Ben' },
  ],
};
const UNTITLED: KindleBook = { asin: B, title: null, people: [{ id: 2, display_name: 'Ben' }] };

const REQUEST: KindleRequest = {
  id: 7,
  asin: B,
  title: null,
  sample: false,
  asked_at: '2026-11-30T16:12:00Z',
  requester: { user_id: 1, name: 'Ava' },
};

function serve(tab: IntegrationTab, over: Partial<KindleView> = {}) {
  const body: KindleView = {
    enabled: true,
    people: [AVA, BEN, CHLOE],
    books: [TITLED, UNTITLED],
    requests: [],
    ...over,
  };
  server.use(http.get(BASE, () => HttpResponse.json(body)));
  return renderPage(<KindlePage />, {
    path: `/integrations/kindle?tab=${tab}`,
    pattern: '*',
  });
}

const click = async (name: string | RegExp) =>
  userEvent.click(await screen.findByRole('button', { name }));

/** Opens "Add a book". */
async function openForm() {
  await click('Add a book');
  return within(await screen.findByRole('form', { name: 'Add a book' }));
}

/** Records each body (or path) sent to `method path`; answers with a notice. */
function record(method: 'put' | 'post' | 'delete', path: string, code: string) {
  const sent: unknown[] = [];
  server.use(
    http[method](`${BASE}${path}`, async ({ request: req, params }) => {
      sent.push(method === 'delete' ? params : await req.json());
      return ok(code);
    }),
  );
  return sent;
}

/** The answer to a pasted link, by the link. */
function readsLinks(answers: Record<string, string | null>) {
  server.use(
    http.post(`${BASE}/link`, async ({ request: req }) => {
      const { link } = (await req.json()) as { link: string };
      return link in answers
        ? HttpResponse.json({ asin: A, title: answers[link] })
        : HttpResponse.json(
            { error: { code: 'kindle.book.bad_link', text: 'No', params: {}, field: 'link' } },
            { status: 400 },
          );
    }),
  );
}

async function confirmIn(name: string, button: string) {
  const dialog = await screen.findByRole('dialog', { name });
  await userEvent.click(within(dialog).getByRole('button', { name: button }));
}

describe('the switch', () => {
  it('says what it does while off and turns on after the admin agrees', async () => {
    const sent = record('put', '/enabled', 'kindle.enable.on');
    serve('setup', { enabled: false });
    expect(await screen.findByText('Off. When on, only books you approve open.')).toBeVisible();
    expect(screen.getByText(/only approved books and their samples open/)).toBeVisible();
    expect(screen.getByText(/2 approvals from before are kept/)).toBeVisible();
    await click('Turn on Kindle approvals');
    const dialog = await screen.findByRole('dialog', { name: 'Turn on Amazon Kindle?' });
    expect(
      within(dialog).getByText('2 people switched on before are checked again at once.'),
    ).toBeInTheDocument();
    expect(sent).toEqual([]);
    await userEvent.click(within(dialog).getByRole('button', { name: 'Agree' }));
    await waitFor(() => {
      expect(sent).toEqual([{ enabled: true }]);
    });
  });

  it('turns off after the admin agrees', async () => {
    const sent = record('put', '/enabled', 'kindle.enable.off');
    serve('setup');
    await click('Turn off Kindle approvals');
    await confirmIn('Turn off Amazon Kindle?', 'Agree');
    await waitFor(() => {
      expect(sent).toEqual([{ enabled: false }]);
    });
  });

  it.each([
    [true, 'Turn off Kindle approvals', 'Turn off Amazon Kindle?'],
    [false, 'Turn on Kindle approvals', 'Turn on Amazon Kindle?'],
  ])('changes nothing when the admin cancels (on: %s)', async (enabled, button, title) => {
    const sent = record('put', '/enabled', 'kindle.enable.on');
    serve('setup', { enabled });
    await click(button);
    await confirmIn(title, 'Cancel');
    await waitFor(() => {
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    });
    expect(sent).toEqual([]);
  });

  it.each([true, false])('has the steps whether it is on or not (%s)', async (enabled) => {
    serve('setup', { enabled });
    expect(
      await screen.findByRole('link', { name: 'How to set up Amazon Kindle' }),
    ).toHaveAttribute('href', '/integrations/kindle/setup');
  });
});

describe('the children', () => {
  it('says how it is for each, and names the devices the reader does not open on', async () => {
    const sent = record('put', '/people/3', 'kindle.person.saved');
    serve('children');
    expect(await screen.findByText('On. 1 book approved.')).toBeInTheDocument();
    expect(
      screen.getByText('On. 2 books approved. None of their devices is ready.'),
    ).toBeInTheDocument();
    expect(screen.getByText("Off. Kindle books aren't checked.")).toBeInTheDocument();
    await click(/^See why/);
    const why = within(await screen.findByRole('dialog'));
    expect(why.getByRole('link', { name: 'Tablet' })).toHaveAttribute('href', '/devices/6');
    await userEvent.click(why.getByRole('button', { name: 'Close' }));
    await waitFor(() => {
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    });
    await click('Turn on for Chloe');
    await waitFor(() => {
      expect(sent).toEqual([{ enabled: true }]);
    });
  });

  it('turns it off for one child', async () => {
    const sent = record('put', '/people/1', 'kindle.person.saved');
    serve('children');
    await click('Change: Ava');
    await click('Turn off for Ava');
    await waitFor(() => {
      expect(sent).toEqual([{ enabled: false }]);
    });
  });
});

describe('adding a book', () => {
  it("links to the parent's own Kindle library", async () => {
    serve('approved', { books: [] });
    const form = await openForm();
    const link = form.getByRole('link', { name: 'Open your Kindle library' });
    expect(link).toHaveAttribute('href', 'https://read.amazon.com/kindle-library');
    expect(link).toHaveAttribute('target', '_blank');
    expect(link).toHaveAttribute('rel', 'noopener noreferrer');
  });

  it('says why an edition that is not for the reader is refused', async () => {
    server.use(
      http.post(`${BASE}/books`, () =>
        HttpResponse.json(
          {
            error: {
              code: 'kindle.book.not_kindle',
              text: 'server words',
              params: { binding: 'Paperback' },
              field: 'link',
            },
          },
          { status: 400 },
        ),
      ),
    );
    readsLinks({});
    serve('approved');
    const form = await openForm();
    await userEvent.click(form.getByLabelText('Amazon link or book ID'));
    await userEvent.paste(A);
    await userEvent.click(form.getByRole('checkbox', { name: 'Ben' }));
    await userEvent.click(form.getByRole('button', { name: 'Approve' }));
    expect(
      await screen.findByText(
        "That isn't the Kindle edition (Paperback). Copy the Kindle edition's link.",
      ),
    ).toBeInTheDocument();
  });

  it("takes the link's title until the parent types one", async () => {
    const sent = record('post', '/books', 'kindle.book.approved');
    readsLinks({ [LINK]: 'Treasure Island' });
    serve('approved');
    const form = await openForm();
    const add = form.getByRole('button', { name: 'Approve' });
    expect(add).toBeDisabled();

    await userEvent.click(form.getByLabelText('Amazon link or book ID'));
    await userEvent.paste(LINK);
    const title = form.getByLabelText('Title');
    await waitFor(() => {
      expect(title).toHaveValue('Treasure Island');
    });
    expect(add).toBeDisabled();
    await userEvent.click(form.getByRole('checkbox', { name: 'Ben' }));
    await userEvent.clear(title);
    await userEvent.type(title, 'Mine');
    await userEvent.click(add);

    await waitFor(() => {
      expect(sent).toEqual([{ link: LINK, title: 'Mine', user_ids: [2] }]);
    });
    await waitFor(() => {
      expect(screen.queryByRole('form', { name: 'Add a book' })).not.toBeInTheDocument();
    });
  });

  it('adds a book without a title', async () => {
    const sent = record('post', '/books', 'kindle.book.approved');
    readsLinks({ [A]: null });
    serve('approved');
    const form = await openForm();
    await userEvent.type(form.getByLabelText('Amazon link or book ID'), A);
    await userEvent.click(form.getByRole('checkbox', { name: 'Ava' }));
    await userEvent.click(form.getByRole('button', { name: 'Approve' }));
    await waitFor(() => {
      expect(sent).toEqual([{ link: A, title: '', user_ids: [1] }]);
    });
  });

  it('needs a link as well as a person', async () => {
    serve('approved');
    const form = await openForm();
    await userEvent.click(form.getByRole('checkbox', { name: 'Ava' }));
    expect(form.getByRole('button', { name: 'Approve' })).toBeDisabled();
  });

  it("never sends one link's title with another link", async () => {
    const sent = record('post', '/books', 'kindle.book.approved');
    readsLinks({ [LINK]: 'Treasure Island' });
    serve('approved');
    const form = await openForm();
    const link = form.getByLabelText('Amazon link or book ID');
    await userEvent.click(link);
    await userEvent.paste(LINK);
    await waitFor(() => {
      expect(form.getByLabelText('Title')).toHaveValue('Treasure Island');
    });
    await userEvent.click(form.getByRole('checkbox', { name: 'Ava' }));
    await userEvent.clear(link);
    await userEvent.paste(B);
    await userEvent.click(form.getByRole('button', { name: 'Approve' }));
    await waitFor(() => {
      expect(sent).toEqual([{ link: B, title: '', user_ids: [1] }]);
    });
  });

  it('says at the field what is wrong with a link, until it is changed', async () => {
    readsLinks({});
    server.use(
      http.post(`${BASE}/books`, () =>
        HttpResponse.json(
          { error: { code: 'kindle.book.short_link', text: 'No', params: {}, field: 'link' } },
          { status: 400 },
        ),
      ),
    );
    serve('approved');
    const form = await openForm();
    const link = form.getByLabelText('Amazon link or book ID');
    await userEvent.type(link, 'https://a.co/d/x');
    await userEvent.click(form.getByRole('checkbox', { name: 'Ava' }));
    await userEvent.click(form.getByRole('button', { name: 'Approve' }));
    expect(await screen.findByText(/Short links don't hold the book's ID/)).toBeInTheDocument();
    expect(link).toHaveValue('https://a.co/d/x');
    await userEvent.type(link, 'y');
    expect(screen.queryByText(/Short links/)).not.toBeInTheDocument();
  });
});

describe('the approved books', () => {
  it('shows each with its people, linked to its page on Amazon', async () => {
    server.use(
      http.get('/api/v1/meta', () =>
        HttpResponse.json({
          ...meta,
          admin_links: { ...meta.admin_links, kindle: { book: 'https://www.amazon.com/dp/{id}' } },
        }),
      ),
    );
    serve('approved');
    expect(await screen.findByRole('link', { name: 'Alice in Wonderland' })).toHaveAttribute(
      'href',
      `https://www.amazon.com/dp/${A}`,
    );
    expect(screen.getByText('For Ava and Ben.')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: `Book ${B}` })).toHaveAttribute(
      'href',
      `https://www.amazon.com/dp/${B}`,
    );
    expect(screen.getByText('For Ben. No title yet.')).toBeInTheDocument();
    expect(document.querySelector('img')).toBeNull();
  });

  it('finds one by its ID', async () => {
    serve('approved');
    await userEvent.type(await screen.findByLabelText('Find'), A);
    expect(screen.getByText('Alice in Wonderland')).toBeInTheDocument();
    expect(screen.queryByText(`Book ${B}`)).not.toBeInTheDocument();
  });

  it('a title changed elsewhere meanwhile shows in the open form', async () => {
    const { queryClient } = serve('approved');
    await click('Change: Alice in Wonderland');
    await click('Change: the title of Alice in Wonderland');
    const books = [{ ...TITLED, title: 'Treasure Island' }];
    server.use(
      http.get(BASE, () =>
        HttpResponse.json({ enabled: true, people: [AVA], books, requests: [] }),
      ),
    );
    await act(() => queryClient.invalidateQueries());
    await waitFor(() => {
      expect(screen.getByLabelText('Title')).toHaveValue('Treasure Island');
    });
  });

  it('changes the title, and leaves who it is for', async () => {
    const sent = record('put', `/books/${A}`, 'kindle.book.saved');
    serve('approved');
    await click('Change: Alice in Wonderland');
    expect(screen.getByText(`Book ID ${A}`)).toBeInTheDocument();
    await click('Change: the title of Alice in Wonderland');
    const title = screen.getByLabelText('Title');
    expect(title).toHaveValue('Alice in Wonderland');
    await userEvent.clear(title);
    await userEvent.type(title, 'Alice');
    await click('Save');
    await waitFor(() => {
      expect(sent).toEqual([{ title: 'Alice', user_ids: [1, 2] }]);
    });
  });

  it('changes who it is for, and leaves the title', async () => {
    const sent = record('put', '/books/:asin', 'kindle.book.saved');
    serve('approved');
    await click('Change: Alice in Wonderland');
    await click('Change: who Alice in Wonderland is for');
    const who = within(screen.getByRole('group', { name: 'Who it is for' }));
    await userEvent.click(who.getByLabelText('Ava'));
    await userEvent.click(who.getByLabelText('Chloe'));
    await click('Save');
    await waitFor(() => {
      expect(sent).toEqual([{ title: 'Alice in Wonderland', user_ids: [2, 3] }]);
    });
  });

  it('removes an approval after saying what stays readable', async () => {
    const sent = record('delete', '/books/:asin', 'kindle.book.removed');
    serve('approved');
    await click('Change: Alice in Wonderland');
    await click('Remove the approval for Alice in Wonderland');
    const dialog = await screen.findByRole('dialog', {
      name: 'Remove the approval for Alice in Wonderland?',
    });
    expect(dialog).toHaveTextContent(/Ava and Ben can't open it anymore.*already loaded/);
    expect(sent).toEqual([]);
    await userEvent.click(within(dialog).getByRole('button', { name: 'Remove' }));
    await waitFor(() => {
      expect(sent).toEqual([{ asin: A }]);
    });
  });

  it('has no link to Amazon when the registry gives none', async () => {
    serve('approved');
    expect(await screen.findByText('Alice in Wonderland')).toBeInTheDocument();
    expect(screen.queryByRole('link', { name: 'Alice in Wonderland' })).not.toBeInTheDocument();
  });

  it('says when there are none', async () => {
    serve('approved', { books: [] });
    expect(await screen.findByText('Nothing approved yet.')).toBeInTheDocument();
  });
});

describe('requests', () => {
  it.each([
    ['', ''],
    ['Treasure Island', 'Treasure Island'],
  ])('approves for the child who asked, with a title or without', async (typed, title) => {
    const sent = record('post', '/requests/7/decision', 'kindle.book.approved');
    serve('waiting', { requests: [REQUEST], books: [] });
    const field = await screen.findByLabelText(`Title for Book ${B} (optional)`);
    if (typed) await userEvent.type(field, typed);
    await userEvent.click(screen.getByRole('button', { name: `Approve Book ${B} for Ava` }));
    await waitFor(() => {
      expect(sent).toEqual([{ action: 'approve', title }]);
    });
  });

  it('asks for no title when the book has one, and marks a sample', async () => {
    const sent = record('post', '/requests/7/decision', 'kindle.request.declined');
    serve('waiting', {
      requests: [{ ...REQUEST, title: 'Treasure Island', sample: true }],
      books: [],
    });
    expect(await screen.findByText('Treasure Island')).toBeInTheDocument();
    expect(screen.getByText('Sample of a book.')).toBeInTheDocument();
    expect(screen.queryByLabelText(/Title for/)).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Decline Treasure Island' }));
    await waitFor(() => {
      expect(sent).toEqual([{ action: 'decline' }]);
    });
  });

  it.each([{ requester: { user_id: null, name: 'Tablet' } }, { asin: null }])(
    'can only decline a request without a person or a book',
    async (over) => {
      serve('waiting', { requests: [{ ...REQUEST, ...over }] });
      expect(await screen.findByRole('button', { name: /^Approve / })).toBeDisabled();
      expect(screen.getByRole('button', { name: /^Decline/ })).toBeEnabled();
    },
  );
});
