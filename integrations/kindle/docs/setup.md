# Amazon Kindle setup

How a parent turns the Amazon Kindle integration on, approves books, and what a child then sees. Read it when setting it up or changing the in-dashboard help (`spa/src/integrations/kindle/KindleSetupHelpPage.tsx`), which has the same steps: keep the two in step.

**Source:** `integrations/kindle/admin.py`, `links.py`, `webapi.py`; the dashboard side in `spa/src/integrations/kindle/`

**Related:** [What the integration does](features.md) · [Its tables](schema.md)

## At a glance

- **No account, key or login is given to OptiGate.** It asks Amazon only for a book's title, by its ID. The child signs in to Amazon in Chrome as usual.
- The child's device must have **"Single pages and shows"** on; otherwise `read.amazon.com` doesn't open on it at all.
- Turning it on changes nothing until a person is switched on.

## Steps

1. **Integrations > Amazon Kindle > Setup > Turn on.**
2. **Children:** turn it on for each child. "See why" names the devices the reader won't open on.
3. **Add a book:** open a book in your Kindle library (`read.amazon.com/kindle-library`), or find the **Kindle edition** on Amazon, and copy the address, or the ID (the ten characters after `asin=` or `/dp/`). Paste it; the title fills in. Check or change it, tick who it is for and choose **Approve**. A paperback has another ID and is refused.
4. **On the child's device, in Chrome:** open the book from **My Content** on the Kids Dashboard, or go to `read.amazon.com`, and sign in to Amazon.

A child who tries another book gets the block page and can ask; the request is on the Amazon Kindle page and in the Report.

## Good to know

- The Kindle app can't download or sync books for the child; approved books open in Chrome. Books already downloaded in the app stay readable until you remove them from the device (in the app, **Remove download**).
- Amazon's library shows every title and cover of the account. Only opening one is checked.
- A removed approval applies to the next page asked for; about 12 pages already loaded can still be read.
- Schedules and categories apply as to any other site.
- Samples open only for approved books, and not inside other websites.
- The notebook and manga don't open.

## Messages

| Message (`code`) | Meaning |
|---|---|
| "That isn't a link to a book on Amazon, or a book ID." (`kindle.book.bad_link`) | Nothing was added; copy the book's own page address |
| "Short links don't hold the book's ID..." (`kindle.book.short_link`) | Open the short link and copy the long address |
| "That isn't the Kindle edition (Paperback)..." (`kindle.book.not_kindle`) | Amazon says the ID is another edition; copy the Kindle edition's link |
| "Choose who this is approved for." (`kindle.access.required`) | Nobody was ticked |
| "Turn on Amazon Kindle first." (`kindle.disabled`) | A person can't be switched while it is off |
| "Amazon Kindle isn't switched on for anyone." (`kindle.report.nobody_on`) | "For everyone" on the Report had nobody to approve for |

## Turning it off

Off, for a person or for all, the check stops and `read.amazon.com` opens again on the devices it applied to, where nothing else blocks it. Approvals, requests and who is switched on are kept.

**Before rolling back to images without this folder, turn it off first.** Older code keeps the decrypted site in the database but doesn't know who it is for: it would deny `read.amazon.com` to every undecrypted device.
