"""Business logic shared by the legacy HTML routes (dashboard.py) and the
JSON API (webapi/). See spa/steps/03-api-foundation.md.

Rules for every function in this package:

- Takes an open sqlite3 connection as its first argument; never calls
  get_db() itself, never imports flask, never reads `request`. Anything
  request-derived (client IP, the Host the browser used) is a parameter.
- Returns a Notice (or a small dataclass/dict for reads) on success and
  raises ServiceError on a user-facing failure. A bug is still an ordinary
  exception.
- Keeps the exact English wording the legacy page used, in Notice.text /
  ServiceError.text, so the legacy flash messages (and the tests that
  assert them) don't change. Notice.code / ServiceError.code is the stable
  i18n key the SPA translates (spa/src/i18n/locales/en/server.json).
- Owns its own transaction/commit, exactly as the route it came from did.
"""
