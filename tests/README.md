# Tier-1 test suite

Pure-Python tests for `common/`, `proxy/`, `controller/`, `defaults/` and
`dashboard/`. Nothing needs Docker or the network: every test gets its own
throwaway SQLite file, and any real HTTP call fails the test.

```bash
pip install -r requirements-dev.txt -r dashboard/requirements.txt
pytest
```

Run from the repository root. The full guide (every test layer: pytest, Go,
SPA unit and end-to-end; CI; fixtures; conventions; and a map of every test
file) is [docs/testing/overview.md](../docs/testing/overview.md).
