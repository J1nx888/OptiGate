# Amazon Kindle integration

The server side of OptiGate's Amazon Kindle integration: a
parent approves which books a child may read in Chrome at
`read.amazon.com`.

Its screens are in `spa/src/integrations/kindle/`.

| File | Role |
|---|---|
| `paths.py` | reads a request: its kind and the books it names |
| `decision.py` | decides it from `kd_approvals` |
| `proxy.py` | the proxy's check: joins the two and logs |
| `links.py` | reads what a parent pastes: a book's ID and a title, without asking Amazon |
| `amazon.py`, `titles.py` | a book's title: asks Amazon by its ID, keeps the answer, and says whose title wins |
| `admin.py`, `webapi.py` | the admin service and its API: the switches, books, approvals, requests |
| `kid_tile.py`, `approved_list.py`, `kid_books.py`, `covers.py` | the Kids Dashboard's part: the tile's count, the approved list, "New", and covers |
| `report.py`, `report_approve.py` | the Report's and the Kids Dashboard's part |

- [What it does](docs/features.md): the book check, the network rules,
  approving, the Kids Dashboard, and where each part lives.
- [Setup](docs/setup.md): turning it on, approving a book, the messages,
  and what to do before a rollback.
- [Tables](docs/schema.md): the `kd_*` tables, the setting and backups.
- Design record: the decisions, the
  request table and the known gaps.
- Plan and evidence: the internal planning notes.
