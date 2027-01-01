# What the Amazon Kindle integration does

How OptiGate decides which Kindle books a child may read in Chrome, what it changes on the network, what the parent and the child see, and where each part lives. Read it before changing the check, the Report's Kindle rows or either dashboard's Kindle parts.

**Source:** `integrations/kindle/paths.py` (`KindleRequest`, `KnownPaths`, `Query`, `BookId`), `decision.py` (`BookPolicy`, `Approvals`), `proxy.py` (`decide`), `registry.py` (the `Site`), `config.py`, `links.py` (`PastedBook`, `BookTitle`), `amazon.py` (`Amazon`, `Edition`), `titles.py` (`Titles`, `LookupStore`), `admin.py` (`KindleAdmin`, `Bookshelf`, `KidAsks`), `webapi.py`, `report.py`, `report_approve.py`, `kid_tile.py`, `approved_list.py`, `kid_books.py`, `covers.py`; the dashboard side in `spa/src/integrations/kindle/`

**Related:** [Setup](setup.md) · [Its tables](schema.md) · Design record · [Integration folders](../../../docs/architecture/integration-folders.md)

## At a glance

- **Optional and off by default.** While it is off, or on for nobody, nothing on the network differs from an install without the folder.
- **Per person.** A parent switches it on for a child (the page's Children tab); it applies to all of that child's devices.
- **Only approved books open**, with their samples, at `read.amazon.com`. Anything else there is refused unless it is a known request that isn't about one book.
- **A book is one edition**, known by Amazon's ten-character ID. Another edition of the same title has its own ID and needs its own approval.
- **Chrome only.** The Kindle app can't be checked per book, so it is blocked from getting books (below). E-readers and Fire tablets aren't checked.
- **Amazon's library still shows every title and cover** of the account; the check is on opening them.
- **The box asks Amazon only for a book's title**, by its ID and without a login (`amazon.py`). Nothing is allowed or refused by the answer. A child's own browser loads the covers.
- **Existing schedules and categories decide when** `read.amazon.com` opens; the integration decides **which books**.

## The network

The registry entry (`registry.py`) is a `Site` for `read.amazon.com`:

- On a switched-on person's devices that OptiGate decrypts (SSL-Bump), that site is decrypted. `www.amazon.com`, sign-in and payment are not.
- On their devices OptiGate can't decrypt, **`read.amazon.com` doesn't open at all**. The child's row says so, and "See why" names those devices.
- On all their devices, the other countries' reader sites (`config.OTHER_READER_HOSTS`) are denied at DNS: they serve the same samples. `read.amazon.com`'s own CloudFront name must never join that list: the DNS App re-checks alias targets, so it would deny the site itself.
- On all their devices, the hosts the **Kindle app** gets books from (`config.APP_BOOK_HOSTS`: delivery, download, library sync) are denied at DNS too. Its connections aren't decrypted and don't name the book, so it can't be checked per book. Books already downloaded stay readable offline until they are removed from the device. The shared `www.amazon.com`, `api.amazon.com` and picture hosts stay, so the Amazon site keeps working.
- For everyone else nothing changes.

## The check (proxy.py)

The request is judged as Squid wrote it (`squid_helper.Field.raw`), which is what Amazon is sent. An address that isn't a `Field` is refused. Three roles, kept apart: `paths.py` says what the request is and which books it names and never reads the database; `decision.py` answers for one person and never sees a raw path; `proxy.py` joins them and writes the log row.

- **Unknown is refused.** A path must equal an entry of `paths.KnownPaths`, which is the table in the design record.
- **Every book a request names must be approved**, in the path and in the query, also where none is needed. A book's content asked for without an ID is refused.
- **Nothing is tidied up first.** Amazon accepts many spellings of one address, so a name that could mean a book's ID but is spelled unusually, repeated, or has a value that isn't exactly an ID is refused.
- **Approvals are read fresh each time**: a removed one refuses the next request. About 12 pages are already loaded and can still be read.
- **A name under `read.amazon.com`** is decrypted with it and never a known request.
- **Refused although known:** samples embedded on other websites (`/kp/*`), the notebook (highlights of every book), manga and `/service-worker.js`.

| Reason | Meaning | Approve offered |
|---|---|---|
| `kd_book_approved` | An approved book, or its sample, was opened | (allowed) |
| `kd_book_not_approved` | A book that isn't approved for the person | Yes |
| `kd_sample_not_approved` | A sample of such a book | Yes |
| `kd_bad_request` | It doesn't say clearly which book it is for | No |
| `kd_unknown_path` | A part of Amazon's reader that OptiGate doesn't know | No |

A row has the book's ID in `series_id`, its title in `series_name`, and never a query string. Allowed requests other than opening a book aren't logged. As for every integration, a refusal repeated within 5 minutes isn't logged again, so a second try's block page may have no Ask button; the Kids Dashboard's Check screen still offers it.

## Approving

- **On the admin page** (Add a book): paste a link of the Kindle edition, or its ID. `links.py` reads the text alone. Accepted: `amazon.<country>` links with `/dp/<id>` or `/gp/product/<id>`, `read.amazon.com/?asin=<id>`, and an ID holding a digit. A short link (`a.co`, `amzn.to`) is refused, with the reason.
- **The title fills in** (below), or is typed; a book without one shows as "Book &lt;ID&gt;". An ID Amazon says is a paperback, a hardcover or an audiobook is refused with the reason: it approves nothing in the reader.
- **From the Report:** "For this person" approves the book for the row's person; "for everyone" for every person Amazon Kindle is switched on for. A device or a group has no Kindle approval.
- **A kid's request** is the Report's own request mark. The admin page's Waiting tab lists the same asks, so an answer in either place answers both.
- **Change**, beside a book, sets the title or exactly who has the book; nobody ticked removes the approval. Removing keeps the title, for a later request.

The page's parts are in `spa/src/integrations/kindle/` (`AddForm.tsx`, `Requests.tsx`, `Books.tsx`, `Children.tsx`, `Setup.tsx`); `KindlePage.tsx` fills in the layout every integration's page shares ([pages.md](../../../docs/frontend/pages.md#all-integrations-and-the-shared-page-layout)).

## Titles

A request names a book only by its ID, and so does a link from the reader or the Kindle library. Whose title is shown: a parent's, else the refusal's own row, else Amazon's, else (in the add form) the link's words.

- **Asked of** `read.amazon.com/sample/meta/<id>`, which answers without a login. Only the ID is sent, as `OptiGate`; no cookie is kept and no redirect followed. **Never `/sample/meta/with-fallback/`:** for an ID Amazon doesn't know it answers about another product.
- **Not an official interface.** When it fails or changes, titles are missing and everything else works.
- **By the dashboard only**, when the add form reads a link and when a refusal is shown to the child (block page, Check). The proxy never loads the code that asks, and nothing is asked while Amazon Kindle is off.
- **Kept** in `kd_lookups`: an answer is asked for once, an unknown ID again after a day. After a failure nothing is asked for a minute, and that ID for ten. At most 60 IDs an hour, whatever a child tries.
- **The block page** says which book it is; a title found there is also written on the refusal's log rows, so the Report and the request have it.

## The Kids Dashboard

- **The tile:** "Books a parent has said yes to: N". It opens Amazon's library in Chrome.
- **My Content** lists the child's approved books with covers. A book opens `read.amazon.com/?asin=<id>`; one the account has only as a sample probably won't open there.
- **New** announces a newly approved book. A title changed later updates the entry without marking it new again. As for every integration, removing an approval leaves the entry.
- **Approving again** puts a book back on the list of a child who had removed it.
- **Recently blocked** (Check screen) lists a refused book or sample with **Ask a parent**, until it is approved or Amazon Kindle is switched off for the child. Refusals with nothing to approve aren't listed.
- **Covers** (`covers.py`) come from `m.media-amazon.com`, on the child's page only (design D1). A missing one answers 200 with a 1-pixel picture, which `ItemPicture.tsx` treats as missing.

## Known gaps

The design record lists them. The two that go around the check (D2, D5) are also in the [security overview](../../../docs/security/overview.md#known-accepted-gaps).

Not tried yet: Chrome on a PC, a manga, 30 minutes idle.

## Where to change things

| Task | Start here | Also update |
|---|---|---|
| A path Amazon adds to its reader | `paths.py` `KnownPaths` | `tests/test_kindle_paths.py`; the design record's table. Never allow one that carries book content without an ID |
| How a query is read | `paths.py` `Query` | `tests/test_kindle_paths.py`'s variants; run them through a real Squid again (the internal planning notes, K43 and K49) |
| A new reason | `decision.py`, `report.py` | `text.json` `report`; `report_approve.py` if it can be approved |
| Another country's reader site | `config.py` `OTHER_READER_HOSTS` | Check that `read.amazon.com` isn't an alias of it |
| Where the Kindle app gets books | `config.py` `APP_BOOK_HOSTS` | Capture its host names on a device; never one the web reader, sign-in or the Amazon site needs |
| Titles, or Amazon changing its answer | `amazon.py`, `titles.py` | `tests/test_kindle_titles.py` |
| Which links are accepted | `links.py` `PastedBook` | `tests/test_kindle_admin.py`; [setup](setup.md) |
| What the child sees | `kid_books.py`, `approved_list.py`, `text.json` `kids` | `tests/test_kindle_kids.py`, `KidsDashboard.test.tsx` |
