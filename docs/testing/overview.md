# Testing overview

How OptiGate is tested: every test layer and its commands, the CI pipeline, the Python fixtures and fakes, a map of every test file, and the conventions to follow. Read it before writing or moving a test, or when a CI job fails.

**Source:** `tests/` (`conftest.py`, `api_factories.py`, `test_*.py`), `pytest.ini`, `requirements-dev.txt`, `.github/workflows/tests.yml`, `phase3/arp-worker/**/*_test.go`, `phase3/nftables-manager/**/*_test.go`, `spa/vitest.config.ts`, `spa/src/test/`, `spa/src/**/*.test.ts(x)`, `spa/playwright.config.ts`, `spa/e2e/`, `dashboard/e2e_server.py`, `dashboard/dev_server.py`, the internal publishing tools, the internal planning notes, `dns-plugin/tests/`, `dns-plugin/Directory.Build.props`, `dns-plugin/global.json`, `dns-plugin/tools/fetch-technitium-refs.sh`, `tests/test_technitium_pins.py`
**Related:** [Design decisions](../architecture/design-decisions.md) · [Backend overview](../backend/overview.md) · [JSON API](../dashboard/api.md) · [Frontend overview](../frontend/overview.md) · [G1 runbook](../server/g1-runbook.md)

## At a glance

- Five automated layers: Python Tier-1 pytest (`tests/`, 269 files, about 7,400 collected tests), Go unit tests (three modules under `phase3/`: the two services and `gocommon`), C# unit tests for the DNS plugin (`dns-plugin/tests/`, xUnit v3), SPA unit/component tests (Vitest, 110 files) and SPA end-to-end tests (Playwright + axe, 20 specs, desktop and phone). CI adds a `bash -n` / `sh -n` syntax check of every shell script; the publish privacy check runs inside pytest.
- No layer needs Docker, a real network, or a real Squid/HAProxy/Technitium/kernel. Those are verified by hand on a Linux host ([G1 runbook](../server/g1-runbook.md), the Go module READMEs).
- One test needs root: `tests/test_technitium_builder.py`'s compose-capabilities check, which skips for anyone else; CI runs it once more under `sudo` where the runner allows it.
- `pytest` from the repo root is the whole Python suite. `tests/conftest.py` builds `sys.path` itself; every DB test gets its own SQLite file under `tmp_path`; `dashboard.py` is re-imported per app test.
- The autouse `block_network` fixture makes the listed urllib openers raise, so an un-mocked HTTP call fails the test instead of reaching the internet.
- The autouse `_cheap_password_hashing` fixture hashes with 1,000 PBKDF2 rounds instead of 260,000; production hashing cost about half of every app test's time. A test marked `production_hash_strength` keeps the real count (`tests/test_auth.py`).
- CI runs pytest with `-n auto` (one `pytest-xdist` worker per CPU), so a test must not depend on another's order or share a fixed path or port.
- CI is `.github/workflows/tests.yml`: six jobs (`pytest`, `go`, `dotnet`, `shell`, `spa`, `e2e`) on every push to `main` and every pull request, on a self-hosted runner when the repository variable `CI_RUNNER` names one; every action is pinned to a full commit SHA.
- CI runs Python 3.12. The proxy image runs `common/*.py` and the helpers under Debian bookworm's Python 3.11, which CI does not check.
- Cross-check tests tie code to other files: `dashboard/Dockerfile`, `server.json`/`report.json`, `common/backup.py`'s lists, `services/ui_links.py`'s redirect rules, `.env.example`, `setup.sh`, a runbook. See [Tests that change with code](#tests-that-change-with-code).
- Test names are long descriptive sentences, there are no test classes, and Squid/HAProxy config regressions are text checks in their own files.
- A new regression test is proven by breaking the fix on purpose. Undo the break with a targeted string replace, never `git checkout` or `git stash`.
- A Windows run skips more than CI: AF_UNIX, POSIX file modes and `SIGALRM` don't exist there.

## Where to change things

| Task | Start here | Also update |
|---|---|---|
| Test a new `common/` or `controller/` module | new `tests/test_<module>.py` (`tests/test_controller_<module>.py` for the controller) | nothing for `sys.path`: conftest already covers both directories |
| Module opens a new urllib opener | `tests/conftest.py::block_network` (add the opener) | the conftest docstring and error text; the module's tests patch the opener explicitly |
| Add or change a `/api/v1` endpoint | `tests/test_api_<area>.py` (`signed_in` fixture, `tests/api_factories.py`) | `spa/src/i18n/locales/en/server.json` for new codes; `tests/test_api_no_secrets.py::SAMPLE_QUERY` if a parameterless GET needs a query; [api.md](../dashboard/api.md) |
| Change a public route (`/blocked`, `/ca-cert`, `/sw.js`) | `tests/test_public_routes.py` | [routes.md](../dashboard/routes.md) |
| Change where an old classic address leads | `tests/test_classic_redirects.py`, `tests/test_ui_links.py` | `dashboard/services/ui_links.py` |
| Add a top-level `dashboard/*.py` module | `dashboard/Dockerfile` COPY line | guarded by `tests/test_dashboard_dockerfile.py` and `tests/test_host_tuning_status.py` |
| Add an additive DB column or data repair | `common/db.py::_migrate` | new `tests/test_db_<name>_migration.py`; [schema.md](../database/schema.md) |
| Drop a column nothing reads or writes | `common/db.py::RETIRED_COLUMNS` (only once no older image writes it) | `tests/test_db_retired_columns.py`; [schema.md](../database/schema.md) |
| Use a translation on the Kids Dashboard or Watch page | its namespace in `spa/src/i18n/kidsPages.ts` | `spa/src/test/setup.ts` fails the page's test otherwise |
| Add a table or a settings key | `common/db.py` / the reading code | `common/backup.py` (`_ALL_TABLES`/`EXCLUDED_TABLES`, `SETTINGS_ALLOWLIST`/`EXCLUDED_SETTINGS`), checked by `tests/test_backup.py` |
| Add an `access_log` reason | `dashboard/services/report.py` (`ACCESS_LOG_REASON_LABELS`, `UNAPPROVABLE_REASONS`) | `spa/src/i18n/locales/en/report.json`; [schema.md](../database/schema.md) reason table |
| Fix a Squid ACL/protocol regression | `tests/test_squid_conf_regressions.py` | `proxy/squid.conf.template` |
| Fix an sni-router HAProxy/relay regression | `tests/test_haproxy_conf_regressions.py` | `sni-router/haproxy.cfg.template`, `sni-router/entrypoint.sh` |
| Change the dashboard HTTPS front | `tests/test_dashboard_tls_front.py` | `dashboard-tls/haproxy.cfg`, `dashboard-tls/entrypoint.sh` |
| Add a compose variable | `docker-compose.yml` | `.env.example`; `setup.sh`'s `.env` heredoc if it has no default (`tests/test_setup_script.py`) |
| Add a systemd unit or host script | the unit/script | `setup.sh` install, `systemctl enable` + `systemctl restart` lines and the printed `enable --now` fallback (`tests/test_setup_script.py`); the CI `shell` glob if the `.sh` lives elsewhere |
| Change a dashboard-side diagnostic message | the producer (`device_performance.py`, `host_tuning_status.py`, `ipv6_watch.py`, ...) | `spa/src/i18n/diagnosticPatterns.json`, `spa/src/i18n/locales/en/health.json` (`tests/test_diagnostic_patterns.py`) |
| Add an SPA component or page test | `spa/src/<path>/<Name>.test.tsx` next to the component | MSW handlers for every call it makes; thresholds in `spa/vitest.config.ts` only to raise them |
| Add an e2e flow | `spa/e2e/<area>.spec.ts`, following [Keeping the e2e suite reliable](#keeping-the-e2e-suite-reliable) | `dashboard/e2e_server.py` `seed_*()` and its `_ON_REQUEST_SEEDS` if the API can't create the rows |
| Add a Go test | `<package>/<file>_test.go` in the same package | nothing in CI (the matrix runs `./...`); a new Go module needs a `go` matrix entry |
| Add a C# test | the matching `*Tests.cs` under `dns-plugin/tests/` | nothing in CI (the `dotnet` job runs the solution); see [dns-plugin.md](../backend/dns-plugin.md) |
| Edit the runbook's interception kill switch | `docs/server/g1-runbook.md` (path the test reads) | `tests/test_diagnostic_poller.py::test_runbook_kill_switch_names_only_the_interception_services` |
| Bump a GitHub Action | `.github/workflows/tests.yml` | full commit SHA, tag in a comment, release at least 7 days old |

## Test layers

| Layer | Location | Command | Needs | Cannot cover |
|---|---|---|---|---|
| Python Tier-1 | `tests/`, `pytest.ini` | `pytest` | Python 3.12, `requirements-dev.txt` + `dashboard/requirements.txt` | Real Squid/HAProxy/Technitium processes, kernel nftables/ARP, container images, Python 3.11 compatibility of proxy-side code, real third-party APIs |
| Go unit | `phase3/arp-worker/`, `phase3/nftables-manager/`, `phase3/gocommon/` | `go test ./...` in each module | Go per `go.mod` (`go 1.25.0`), Linux (build tags) | Real kernel nftables, real ARP on a NIC, `-race` (needs cgo) |
| C# unit | `dns-plugin/tests/` | `dotnet test dns-plugin/OptiGate.Dns.sln -c Release` | .NET 10 SDK (`dns-plugin/global.json`); Technitium's DLLs once, from `dns-plugin/tools/fetch-technitium-refs.sh` (a download, or git and a source build if that fails) | Technitium itself; the contract fixture only covers the household `build_fixture.py` builds |
| SPA unit/component | `spa/src/**/*.test.ts(x)`, `spa/src/test/` | `yarn test`, `yarn coverage` | Node 24, Yarn 4 via Corepack | The real API (MSW fixtures can drift), real layout, Flask/SPA navigation |
| SPA end-to-end | `spa/e2e/`, `spa/playwright.config.ts`, `dashboard/e2e_server.py` | `yarn e2e` | the above + Chromium + Python with `dashboard/requirements.txt` | Background threads, interception, Technitium, the network, non-Chromium browsers; only critical paths |
| Shell syntax | CI job `shell` | `bash -n` for a bash shebang, `sh -n` (dash) otherwise | bash, dash | Behavior; bashisms dash still parses |

"Tier-1" and "Phase 1" are the names the first test plan used for "Python tests, no containers" (review history). Its Phase 2 and 3 (container smoke test, real devices) remain manual.

## Commands

### Python

```bash
pip install -r requirements-dev.txt -r dashboard/requirements.txt
pytest                                    # the whole suite (pytest.ini: testpaths = tests)
pytest -v -n auto --durations=15          # exactly what CI runs (one worker per CPU)
pytest tests/test_matching.py             # one file
pytest tests/test_logging_dedupe.py::test_window_expiry_allows_a_new_row   # one test
pytest -k "csrf and not login"            # by name expression
pytest -x --lf                            # stop at the first failure / rerun last failures
pytest -rs                                # list skip reasons (useful on Windows)
pytest -n auto                            # parallel (pytest-xdist)
pytest --collect-only -q | tail -1        # the authoritative test count
python -m compileall -q common proxy controller dashboard defaults
python3.11 -m compileall -q common proxy  # the proxy image's interpreter; not run by CI
```

`requirements-dev.txt` holds `pytest`, `pytest-xdist` (parallel runs), `tzdata` (Windows has no system tz database for `zoneinfo`), `pyyaml` (YAML fixtures, compose, units), `cryptography` and `segno`, with what they need, each pinned by version and SHA-256 for Python 3.12 on x86-64 Linux and Windows. A package both files have must be the same version in both (`tests/test_image_pins.py`). `dashboard/requirements.txt` is needed because tests import `dashboard.py` (Flask, waitress). `pyroute2` is not needed: its one user is tested against a fake module.

### Go

```bash
cd phase3/arp-worker              # or phase3/nftables-manager, phase3/gocommon
gofmt -l .                        # must print nothing
go build ./...
go vet ./...
go test ./...
go test ./... -count=10           # flake check; stands in for -race, which needs cgo and a C compiler
go test ./internal/policy -run TestResolveConflicts -v
```

### DNS plugin (C#)

```bash
sh dns-plugin/tools/fetch-technitium-refs.sh                # once, and after a Technitium version change
dotnet restore dns-plugin/OptiGate.Dns.sln --locked-mode   # what CI does; plain restore updates lock files
dotnet test dns-plugin/OptiGate.Dns.sln -c Release
dotnet test dns-plugin/OptiGate.Dns.sln -c Release --filter "FullyQualifiedName~ContractTests"
```

### SPA

```bash
cd spa
corepack enable yarn              # Yarn version comes from package.json "packageManager"
yarn install --immutable
yarn verify                       # lint + format:check + typecheck + coverage + build (the gate)
yarn test                         # vitest run, no coverage
yarn test src/pages/users         # files whose path matches
yarn test -t "bulk delete"        # tests whose name matches
yarn test:watch
yarn coverage                     # with thresholds; report in spa/coverage/
yarn playwright install chromium  # once, before the first e2e run
yarn e2e                          # build, start dashboard/e2e_server.py on :8799 (or $E2E_PORT), run desktop + phone
yarn e2e e2e/users.spec.ts --project=desktop
yarn playwright show-trace test-results/<test>/trace.zip   # traces are kept for failed tests
```

### Local servers

```bash
python dashboard/dev_server.py    # repo root: real dashboard on http://127.0.0.1:8787, persistent throwaway DB
cd spa && yarn dev                # Vite on http://127.0.0.1:5173/app/, proxies Flask paths to :8787
E2E_SEED=watch python dashboard/e2e_server.py   # the e2e backend alone on :8799 (serves spa/dist)
```

| Launcher | Database | Background threads | Credentials | Port |
|---|---|---|---|---|
| `dashboard/dev_server.py` | `<tmp>/optigate_dashboard_dev/dev.db`, kept between runs | yes: it calls `dashboard.main()` (the DNS App's event reader, captive portal on `0.0.0.0:3131` unless `CAPTIVE_PORTAL_DISABLED`, category catalog download from the internet, host-service watchers, TLS maintainer) | `DASHBOARD_USER`/`DASHBOARD_PASSWORD` defaults in the file (dev only) | `DASHBOARD_HOST`/`DASHBOARD_PORT`, default `127.0.0.1:8787` |
| `dashboard/e2e_server.py` | fresh `mkdtemp` directory per launch | none: serves `dashboard.app` with waitress, never reaches the network | e2e-only defaults, mirrored by `E2E_USER`/`E2E_PASSWORD` in `spa/e2e/helpers.ts` | `E2E_PORT`, default 8799 |

Both force `LOCAL_NETWORK` empty (no LAN restriction) and are never copied into an image. `dev_server.py` leaves `OG_SPA_DIST` unset, so `/app/` on :8787 answers 503 unless a build is there; use Vite instead. Vite proxies `/api`, `/static`, `/ca-cert`, `/watch/api` and `/watch/yt` to `OG_FLASK_DEV_URL` (default `http://127.0.0.1:8787`) with `changeOrigin: false`, so Flask's cross-origin write check passes. In development the Watch app is `/app/watch.html`. See [Frontend overview](../frontend/overview.md).


## CI pipeline

`.github/workflows/tests.yml`, workflow `Tests`. Triggers: `push` to `main`, every `pull_request`, and a manual `workflow_dispatch`. A push or pull request that changes only Markdown files (`paths-ignore: ["**.md"]`) skips it. A newer push to the same branch cancels a run that is still queued or running (`concurrency` group `tests-<ref>`). Every job runs on `${{ vars.CI_RUNNER || 'ubuntu-latest' }}`: see [Self-hosted runner](#self-hosted-runner).

`.github/workflows/docs.yml`, workflow `Docs`, runs when a push to `main` or a pull request changes any Markdown file (`paths: ["**.md"]`), including mixed changes. One job, `docs`, on the same runner with the same Python setup: `pytest the internal publishing tools tests/test_diagnostic_poller.py`, the tests that read Markdown (the publish check scans every tracked file for household details). No shipped code reads a `.md` file; `docs/security/decrypt_backup.py` is not Markdown, so changing it still runs the full suite. Branch protection is not available on this plan for a private repository, so a skipped `Tests` run blocks nothing.

Two more workflows run only when their own paths change: `.github/workflows/tunnel-manager.yml` (gofmt, vet and tests of `phase3/tunnel-manager`, also on a `phase3/gocommon` change) and `.github/workflows/android.yml` (the app's unit tests, lint and an unsigned release APK). A run of `android.yml` started by hand, the only kind that uploads an APK to sign, always runs on GitHub's hosted runner, whatever `CI_RUNNER` says: billed minutes in a private repository.

| Job | Needs | Working dir | Steps |
|---|---|---|---|
| `pytest` | | repo root | checkout; setup-python `3.12`; `pip install --require-hashes -r requirements-dev.txt`, then the same for `dashboard/requirements.txt`; `pytest -v -n auto --durations=15`; then, where the runner has passwordless `sudo`, `tests/test_technitium_builder.py -k compose_capabilities` once more as root, which must report `1 passed` (without `sudo` it leaves a notice and passes) |
| `go` (matrix `module`: `phase3/arp-worker`, `phase3/nftables-manager`, `phase3/gocommon`) | | the module | checkout; setup-go with `go-version-file: <module>/go.mod` and cache keyed on `<module>/go.sum`; `gofmt -l .` must be empty; `go vet ./...`; `go test ./...` |
| `dotnet` | | repo root | checkout; `DOTNET_INSTALL_DIR=$HOME/.dotnet` (the self-hosted runner can't write `/usr/share/dotnet`); setup-dotnet with `global-json-file: dns-plugin/global.json`; `sh dns-plugin/tools/fetch-technitium-refs.sh` (Technitium's release archive, or a source build if that fails); `dotnet restore --locked-mode`; `dotnet test dns-plugin/OptiGate.Dns.sln -c Release --no-restore` |
| `shell` | | repo root | checkout; step `sh -n` runs `bash -n` on scripts with a bash shebang and `sh -n` (dash) on the rest, of `setup.sh`, `install.sh`, `*/entrypoint.sh`, `nic-tuning/*.sh`, `diagnostic-poller/*.sh`, `.github/self-hosted-runner/*.sh`, `dns-plugin/tools/*.sh`, `technitium/builder/*.sh`, `technitium/lib/*.sh` (no shebang: `entrypoint.sh` sources them, so `sh`), `safety-worker/bench/*.sh` |
| `spa` | | `spa/` | checkout; setup-node from `spa/.nvmrc` (24); `npm config set min-release-age 7 --location=user`, `npm install -g corepack`, `corepack enable yarn`; `yarn install --immutable`; `yarn lint`, `yarn format:check`, `yarn typecheck`, `yarn coverage`, `yarn build` |
| `e2e` | | `spa/` | checkout; setup-python `3.12`; `pip install -r dashboard/requirements.txt`; setup-node; Corepack; `yarn install --immutable`; `yarn playwright install --with-deps chromium`; `yarn e2e`; on failure, upload `spa/playwright-report` as artifact `playwright-report` (kept 7 days) |

Pinned actions. Each is referenced by full commit SHA with the tag in a comment, so a moved tag can't change what runs. Each SHA was a release at least 7 days old when pinned, the same rule as the SPA's package age gate (`spa/.yarnrc.yml` `npmMinimalAgeGate: "7d"`, `spa/.npmrc` `min-release-age=7`). Update them deliberately.

| Action | Tag |
|---|---|
| `actions/checkout` | v4.4.0 |
| `actions/setup-python` | v5.6.0 |
| `actions/setup-go` | v5.6.0 |
| `actions/setup-dotnet` | v6.0.0 |
| `actions/setup-node` | v4.4.0 |
| `actions/upload-artifact` | v4.6.2 |

In CI, Playwright retries a failed test once and reports through the `github` and `html` reporters. Locally it uses `list` and no retries. A failed `e2e` job can be run again alone with GitHub's "Re-run failed jobs"; `pytest` and `spa` are not repeated. Read [Keeping the e2e suite reliable](#keeping-the-e2e-suite-reliable) before re-running to get past a failure.

### Self-hosted runner

GitHub-hosted minutes are billed per job, rounded up, and one run of this workflow costs about 25 of them in a private repository. The repository variable `CI_RUNNER` chooses where the jobs run instead:

| `CI_RUNNER` | Jobs run on | Cost |
|---|---|---|
| `optigate-ci` | the self-hosted runners with that label (not an APK to sign, above) | none |
| unset | `ubuntu-latest` (GitHub-hosted) | billed minutes in a private repository, free in a public one |

```bash
gh variable set CI_RUNNER --body optigate-ci    # use the self-hosted runners
gh variable delete CI_RUNNER                    # back to GitHub-hosted
```

`.github/self-hosted-runner/start.sh` starts the runners on any Linux machine with Docker, as containers of GitHub's own runner image (pinned by digest), three by default. It needs docker-group membership only. Registration tokens come from a machine signed in to GitHub as a repo admin and are piped in, one per runner:

```bash
for i in 1 2 3; do gh api -X POST repos/OWNER/REPO/actions/runners/registration-token -q .token; done   | ssh USER@HOST 'bash start.sh https://github.com/OWNER/REPO 3'
```

- The containers restart with the Docker daemon. Booting the machine brings the runners back; nothing has to be started by hand.
- While the machine is off, jobs wait in the queue (GitHub drops a job that has waited 24 hours). The `concurrency` rule keeps only the newest run per branch, so a day of pushes costs one run when the machine comes up.
- A runner container has no Docker socket and no host directory mounted, so a job cannot read the host's files or other containers' data. It does have root inside its own container (`sudo`, which `playwright install --with-deps` needs).
- Unlike a GitHub-hosted runner, the container is not thrown away after a job: installed Python packages, the Yarn cache and Playwright's browsers stay between runs. `actions/checkout` still cleans the working tree every time.
- Use a self-hosted runner only while the repository is private. In a public repository a pull request from a fork would run its code on the machine; leave `CI_RUNNER` unset there.
- Every runner container sees all of the machine's CPUs (`pytest -n auto` starts one worker per CPU in each), so more runners on the same machine only share the same cores: a run waits less in the queue, but each job runs slower. Vitest therefore takes half the CPUs when `CI` is set (`spa/vitest.config.ts`): with one worker per CPU beside pytest and the app build, MUI page tests passed their 15 s timeout. Add CPUs first, then about one runner per 2-4 of them (`start.sh <repo-url> <count>` adds only the missing ones; the test VM has 8 CPUs and 3 runners). Each runner is capped at 4 GB of memory, which `android/gradle.properties` sizes the build for; `docker update --memory 4g --memory-swap 4g optigate-ci-runner-N` changes a running one's cap without registering it again.
- Removing a runner: `docker rm -f optigate-ci-runner-N`, then delete the offline runner under the repository's Settings, Actions, Runners.

## Python test architecture

### Import path

`tests/conftest.py` inserts `common/`, `proxy/`, `dashboard/`, `defaults/` and `controller/` at the front of `sys.path`, each one flat, with no package layer. The images do the same: they flat-copy those modules into `/opt/optigate/` (proxy) or `/app/` (dashboard, controller), and every module imports bare (`import db`, `from ipc_client import Target`). Building the path in Python also avoids `PYTHONPATH`, whose separator is `;` in PowerShell and `:` in Git Bash. Nobody sets `PYTHONPATH` to run the suite.

- `controller/` ends up first on the path, `common/` last. Module basenames must stay unique across the five directories (they are today).
- `dashboard/` on the path makes `services` and `webapi` importable as packages: `from services import report`.
- `tests/` has no `__init__.py`, so pytest's default import mode puts it on the path too. That is why `from api_factories import make_user` and `from conftest import API_ADMIN_USER` work.
- The proxy helpers' own `sys.path.insert(0, "/opt/optigate")` does nothing off-container.

### The DNS contract fixture

`tests/dns_contract/` pins what the controller's DNS policy says and what a DNS server must answer from it. `build_fixture.py` creates one household (Alex with a tablet and a bump-eligible laptop, Sam, a TV group, Kim paused so her tablet is quarantined, a bump and a splice domain, two Always Allow entries, YouTube switched on for Alex) in an in-memory database, compiles it with `dns_policy.PolicyCompiler` (fixed `NOW`, block-page address and `generated_at`), and writes `policy.json` plus `decisions.json`: one line per `CASES` entry from `reference_decide()`. `tests/test_dns_contract.py` fails when either file no longer matches the code; after an intended change run `python tests/dns_contract/build_fixture.py --write` and commit the diff. Tests import it as `from dns_contract import build_fixture` (`tests/` is on the path and the folder has no `__init__.py`). Both JSON files keep LF endings on every checkout (`.gitattributes`). `sets/category-<id>.hset` are generated with the policy (binary, see `.gitattributes`). Categories are pinned at fixed `domains_version` values in `create_household()`: a change to a category's entries needs a new pinned version, or the drift test fails. `reference_decide()` reads the checked-in set files, as the C# `ContractTests` do. `sets/filterlist-1.hset` and `.rules` are the household list's files, compiled from `FILTER_LIST_RULES` by `write_filter_list_files()` at the pinned `FILTER_LIST_VERSION`; the `.rules` file is LF (`.gitattributes`).

### Database isolation

`common/db.py` reads `OG_DB_PATH` once, at import, into `db.DB_PATH`. Conftest sets `OG_DB_PATH` (via `setdefault`) to `<tmp>/optigate_pytest_default.db` before anything imports `db`, so a stray import never touches `/config/optigate.db`. Tests isolate by monkeypatching `db.DB_PATH` to a file under `tmp_path`: `db.get_conn()` reads that attribute on every call. Connections autocommit (`isolation_level=None`) with WAL, `busy_timeout=5000` and foreign keys on. Direct-SQL helpers therefore need no `commit()`.

### Dashboard reload

`dashboard.py` runs `db.init_db()` and `bootstrap_admin()` at import time. `api_app` (conftest) sets `DASHBOARD_USER`/`DASHBOARD_PASSWORD`, remove `LOCAL_NETWORK`, repoint `db.DB_PATH`, then `importlib.reload(dashboard)`. Each test gets a new Flask app, a new admin and new module state (the admin login limiter `_ADMIN_LOGIN_LIMITER` lives there). Only `dashboard.py` is reloaded. `services/`, `webapi/` and the side-server modules keep their module state, so their tests reset singletons with fixtures (`_reset_rate_limit` in `test_captive_portal_server.py`, `reset_shared_resolver` in `test_cr_api.py`, `reset_module_singleton` in `test_series_resolve.py`, `_forget` in `test_destination_check.py`). A test that needs `import dashboard` without the app fixtures requests `conn` first, so the import-time setup lands on the isolated DB (`dashboard_module` in `test_dashboard_tls_front.py`).

### Shared fixtures

| Fixture | Defined in | Autouse | Gives you |
|---|---|---|---|
| `block_network` | `tests/conftest.py` | yes | Patches the urllib openers listed under [Network-free rule](#network-free-rule) to raise `RuntimeError` |
| `conn` | `tests/conftest.py` | no | A fresh connection to `tmp_path/test.db`, schema and migrations applied, no rows |
| `wait_until` | `tests/conftest.py` | no | `wait(condition, timeout=5.0, poll=0.01)`: polls until truthy and returns the last value |
| `certificate` | `tests/conftest.py` | no | A throwaway self-signed certificate and key in one file (like `dashboard.pem`) from the openssl CLI; skips the test where the CLI is missing |
| `api_app` | `tests/conftest.py` | no | Reloaded app on `tmp_path/api_test.db`, admin `API_ADMIN_USER`/`API_ADMIN_PASSWORD`, `testing=True`, `OG_SPA_DIST` pointing at a missing directory (SPA "not built") |
| `api_client` | `tests/conftest.py` | no | `api_app.test_client()`, not signed in |
| `signed_in` | `tests/conftest.py` | no | An `ApiSession` signed in through `POST /api/v1/auth/login`: keeps the cookie; `post`/`put`/`patch` add `X-CSRF-Token` and a JSON body (`{}` by default, multipart with `data=`); `delete` adds the header; `.client` and `.csrf_token` are exposed |

### API factories

`tests/api_factories.py` inserts rows with direct SQL, so an API test never depends on another endpoint working. Each factory returns the new row's id. Column lists must match `common/db.py`; check them when adding a factory.

| Factory | Inserts | Defaults |
|---|---|---|
| `make_user(username, display_name, password)` | `users` | `kid1`, `Alex`, PBKDF2-hashed password |
| `make_group(name, ignored=, bypass_login=)` | `groups` | `TVs` |
| `make_device(mac, label, user_id, group_id, ignored=, is_authenticated=)` | `devices` | `aa:bb:cc:dd:ee:01`, authenticated |
| `make_domain(pattern, mode, is_global, note, protected)` | `domains` (`kind='generic'`) | `example\.com`, `splice` |
| `make_schedule(name, *, windows, time_zone, is_global, lockout_all, is_fallback, user_ids, device_ids)` | `schedules`, `schedule_windows`, `schedule_users`, `schedule_devices` | `School`, Mon to Fri 08:00 to 15:00, `UTC` |
| `make_access_log_row(domain, *, username, user_id, device_id, allowed, reason, ts, path, series_id, series_name, approval_requested_at, ip_address)` | `access_log` | blocked, `domain_not_assigned`, now |

### Network-free rule

`block_network` replaces `open` on `cr_api._OPENER`, `category_fetch._OPENER`, `yt_api._OPENER`, `yt_api._PROBE_OPENER`, `services.youtube_assets._OPENER` and `technitium_client._OPENER`. `category_catalog_sync` reuses `category_fetch._fetch()`, so it is covered too. The fixture does not patch `socket.socket` globally: that breaks `ssl.py`'s `class SSLSocket(socket)` the first time `ssl` is imported and produces a confusing `TypeError`. A test that exercises one of these modules patches the opener, or a higher-level seam (`cr_api.SeriesResolver._get_json`, `cr_api.series_title`, `category_fetch._fetch`, `yt_api` operations), itself.

Not covered by the guard: raw sockets (`destination_check` DNS queries to Quad9 and Technitium's box listener, `mdns_lookup`, `active_scan` nudges, `sdnotify`, `haproxy_admin_client`). Tests fake those at their own seams (next table).

### Fakes and seams

| Seam | Technique | Examples |
|---|---|---|
| urllib opener | monkeypatch `<module>._OPENER.open` with a `FakeResponse` | `test_cr_api.py`, `test_category_fetch.py`, `test_yt_api.py`, `test_youtube_assets.py`, `test_technitium_client.py` |
| Client object | a fake class that records calls | `_FakeTechnitium` in `test_controller_technitium_sync.py`; `fake_youtube` in `test_api_youtube.py` |
| Technitium's HTTP API | `tests/technitium_fakes.py`: `FakeTechnitiumApi(...).install(monkeypatch)` replaces `technitium_client._OPENER.open`, so the real client runs; `use_token(monkeypatch, dir)` writes a token file and points `TECHNITIUM_API_TOKEN_FILE` at it (`block_network` points it at the null device) | `test_dns_health.py`, `test_dns_activity.py`, `test_api_health.py`, `test_api_no_secrets.py` |
| UDP sockets | a `_FakeSocket` replacing the module's `socket.socket` | `test_controller_active_scan.py`, `test_controller_mdns_lookup.py`, `test_controller_network_sweep.py`, `test_ipv6_watch.py` |
| DNS resolver | inject `resolvers=`, or the `fake_destination_check` fixture | `test_destination_check.py`, `test_helpers_protocol.py` |
| Linux-only library | `monkeypatch.setitem(sys.modules, "pyroute2", fake)` | `test_controller_rtnetlink_listener.py` |
| AF_UNIX peer | a real socket with the peer driven from a thread | `test_controller_ipc_client.py` (socketpair), `test_controller_readiness.py` and `test_controller_run_integration.py` (bound listener), `test_controller_sni_router_sync.py` (HAProxy admin socket) |
| HTTP server | the real server on port 0, requests through `http.client` | `test_block_page_server.py`, `test_captive_portal_server.py` |
| Source-IP identity | a `device_bindings` row for `127.0.0.1`, the test client's address | `test_watch_api.py`, `test_captive_portal_server.py` |
| Shell script | run a temporary copy with `sh`/`bash`; source it as a library (`OG_SETUP_LIB=1`, `OG_DIAG_LIB=1`); fake binaries first on `PATH`; extract one function | `test_setup_script.py`, `test_diagnostic_poller.py`, `test_host_tuning_status.py` |
| Host files | a fake sysfs/procfs tree under `tmp_path` | `test_nic_health.py`, `test_host_tuning_status.py` |
| Time | pass `now=`, `sleep=` or `clock=` explicitly | `test_controller_readiness.py`, `test_controller_policy_state.py`, `test_destination_check.py` |
| Config text | read the file, assert with regexes | `test_squid_conf_regressions.py`, `test_haproxy_conf_regressions.py`, `test_dashboard_tls_front.py` |
| Real CLI | run the binary, skip if it is missing | `test_dashboard_tls.py` (`openssl`) |

### Platform skips

| Condition | Skipped | Typical on |
|---|---|---|
| no `socket.AF_UNIX` | whole files: `test_controller_ipc_client.py`, `test_controller_sni_router_sync.py`, `test_controller_run_cycle.py`, `test_controller_run_integration.py`; worker tests in `test_controller_readiness.py`; datagram tests in `test_sdnotify.py` | Windows |
| no `signal.SIGALRM` | the three catastrophic-backtracking tests in `test_matching.py` | Windows |
| `os.name == "nt"` (POSIX file modes) | the owner-only file checks in `test_api_settings.py::test_ca_upload`, `test_dashboard_tls.py::test_issued_file_is_owner_readable_only` | Windows |
| no `ip` (iproute2) | `test_controller_discovery.py::test_snapshot_once_against_the_real_ip_neigh_command` | Windows |
| no `openssl` | `test_dashboard_tls.py`; the CA tests in `test_api_settings.py` | machines without an OpenSSL CLI |
| no `sh` / `bash` / `awk` | entrypoint tests in `test_technitium_service.py` and `test_technitium_builder.py::test_the_scripts_are_valid_sh`; script tests in `test_setup_script.py`, `test_nic_tuning_script.py`, `test_diagnostic_poller.py`, `test_path_probe.py`, `test_host_tuning_status.py`, `test_device_performance.py` | shells without Git's tools on `PATH` |
| not Linux (GNU `find`, `sort -z`, `tar`, `/proc`) | `test_technitium_version_switch.py`; the stub builds in `test_technitium_builder.py` | Windows, macOS |

On Linux CI nothing is skipped, so CI is the first real run of an AF_UNIX test written on Windows.

## Test map

All paths are under `tests/`. Each file's docstring names the code under test.

### Common library

| File | Covers |
|---|---|
| `test_filterlist_parser.py` | `common/filterlist_parser.py`: one rule per line shape, wildcards and leading dots as regexes, what is skipped and counted, what is ignored, hosts lines, `$badfilter`, exception lists; every skip reason, uBlock Origin's whole-name options, diagnostics, and the card's labels for the reasons |
| `test_filterlist_preprocess.py` | `common/filterlist_preprocess.py`: includes (directory rule, depth, cycles, size cap, failures, local lists) and `!#if` conditions |
| `test_filter_lists.py` | `common/filter_lists.py`: rule lines round-trip and refuse what the plugin refuses, both files under one version, no version while they differ, temp files found and removed, a linked `sets/` refused |
| `test_safesearch_table.py` | `common/safesearch_table.py`: the bundled engines, the Google snapshot, the engine choice, malformed tables refused |
| `test_dns_status.py` | `common/dns_status.py`: status.json reading, freshness, the problem order and the policy grace |
| `test_dns_versions.py` | `common/dns_versions.py`: versions, the switch request, the JSON settings, the status reader, backup exclusion |
| `test_dns_health.py` | `dashboard/services/dns_health.py` and `services/technitium.py`: the card's facts, every state, the token file, the client on loopback |
| `test_dns_activity.py` | `dashboard/services/dns_activity.py`: Activity's DNS activity: the household part from Technitium's statistics through a fake API, the 30-day cut, clearing the cache |
| `test_dns_local_names.py` | `common/dns_local_names.py`: accepted and refused names and answers, the policy entry, self-aliases |
| `test_hashed_set.py` | `common/hashed_set.py`: the .hset format, its golden hashes, the writer, and `tests/hashed_set_reader.py` (the reader the tests and the contract fixture use; production never reads a set back) |
| `test_atomic_file.py` | `common/atomic_file.py`: whole-file replacement, no temp file left, the mode even from a leftover temp file |
| `test_allowlist_groups.py` | `common/allowlist_groups.py`: a group scope change reaches every member through `matching.device_allowlist_reason()`; join, leave, delete; unique names; the one-time migration of notes into groups |
| `test_auth.py` | `common/auth.py`: PBKDF2 round trip, salting, every malformed or tampered hash, `verify_admin_credentials` failing closed |
| `test_blocklist_parser.py` | `common/blocklist_parser.py`: AdGuard-style, hosts (IPv6 null routes, aliases), bare-domain, full-URL and v2fly formats; comments, dedupe, malformed lines, very long lines |
| `test_category_catalog_sync.py` | `common/category_catalog_sync.py`: `build_catalog()` over v2fly file names (region splits, overrides, drop list, display names), catalog replacement, the `start()` loop |
| `test_category_fetch.py` | `common/category_fetch.py`: subscription into `category_domains` (escaping, manual rows kept, unchanged-hash skip, one transaction, size cap), v2fly `include:` resolution (nesting, cycles, unreachable files, file cap), refusing a redirect to a private address |
| `test_controller_block_page_ip.py` | `common/optigate_rewrite.py::parse_block_page_ip`: only a plain IPv4 host from a `DASHBOARD_URL`-shaped value |
| `test_cr_api.py` | `common/cr_api.py`: token refresh and cache, one retry on 401, `_read_json` error wrapping, every `series_id_of` branch, `series_title` |
| `test_cr_urls.py` | `common/cr_urls.py`: every `RequestKind`; fail-closed `BLOCKED_SHAPE` for malformed ids, percent-encoding, dot segments, doubled slashes |
| `test_dns_protections.py` | `common/dns_protections.py`: defaults, name validation, the 50 cap, storage, damaged rows |
| `test_dns_resolver.py` | `common/dns_resolver.py`: defaults, stored values with per-value fallback, save, validation codes, accepted and refused forwarder forms, settings/set parameters, backup registration |
| `test_destination_check.py` | `common/destination_check.py`: Host vs destination with injected resolvers, Technitium's box listener as the only lookup and Squid's matching `dns_nameservers`, remembered addresses, exemptions, DNS wire parsing, resolvers equal to Squid's `dns_nameservers` |
| `test_dns_wire.py` | `common/dns_wire.py`: query packets, answer codes, A and TXT records, messages that aren't answers or are cut short |
| `test_device_identity.py` | `common/device_identity.py`: `resolve_device()` (active binding, one-time self-heal of an orphaned binding), `resolve_user_for_device()` (a group-assigned device has no user) |
| `test_identity_bindings.py` | `common/identity.py`: `record_binding()` auto-creating a pending device, MAC/IP conflicts, LAN filtering by `local_network`, unconfirmed sightings, `touch_binding_by_ip()`, network events and device moves |
| `test_access_log_writer.py` | `common/access_log_writer.py` and the reply-first loop in `common/squid_helper.py`: the reply precedes the row, a held write lock does not delay it, a log failure never changes it; batching, dedupe, the drop counter |
| `test_category_list_store.py` | `common/category_list_store.py`: a sync writes only the difference, in chunked transactions, with no write lock while staging; a sync cut short is finished by the next run; `db.delete_in_chunks()` |
| `test_logging_dedupe.py` | `common/logging_util.py`: dedupe window and key (user, domain, allowed, series id, path without query), the IP column, a locked DB drops the row, the pending-request count uses its partial index |
| `test_matching.py` | `common/matching.py`: anchored domain matching (the S2.1 bypass cases), path rules, the regex timeout guard, LAN CIDR checks, user/category/schedule applicability, category lookup fast and slow paths, pattern normalisation |
| `test_portable_regex.py` | `common/portable_regex.py`: which hand-written site patterns every regex engine reads alike |
| `test_wildcard_patterns.py` | `common/matching.py` wildcard input: `wildcard_to_pattern()`, `pattern_to_wildcard()`, refusing whole-ending wildcards, the startup migration that escapes legacy patterns |
| `test_nic_health.py` | `common/nic_health.py` on a fake sysfs/procfs tree: primary interface, RPS, drop counters, baseline deltas |
| `test_oui_lookup.py` | `common/oui_lookup.py`: longest-prefix vendor lookup on an injected table, plus sanity checks on `common/data/oui_prefixes.tsv` |
| `test_policy_class.py` | `common/policy_class.py`: `classify_device()` precedence and `bump_eligible()` |
| `test_rate_limit.py` | `common/rate_limit.py`: sliding-window boundaries, expiry, per-key and per-instance independence |
| `test_schedule_eval.py` | `common/schedule_eval.py`: same-day, overnight and all-day windows, time zones and DST, full lockout, overrides, active schedules for a target, next start |
| `test_sdnotify.py` | `common/sdnotify.py`: `NOTIFY_SOCKET`/`WATCHDOG_USEC` parsing and real datagrams |
| `test_series_resolve.py` | `common/series_resolve.py`: positive and negative TTLs, fail-closed without history, the stale-on-error fallback (S2.6), the recorded resolver error |
| `test_technitium_client.py` | `common/technitium_client.py`: Bearer token from the token file, a missing or damaged file failing closed, re-reading a rotated token, form bodies, `status` checks (`error`, `invalid-token`), transport errors, the size cap, the top-list keys, the token kept out of errors |
| `test_system_events.py` | `common/system_events.py`: severities including `info`, cap pruning, failure/recovery callbacks, one row per repeated error per window, the table migration |

### Proxy helpers and config text

| File | Covers |
|---|---|
| `test_helpers_protocol.py` | `common/squid_helper.py`'s line protocol (OK/ERR, field count, percent-decoding, a raising handler) and the decisions of `proxy/sni_helper.py` (bump, trusted, splice, block page) and `proxy/authz_helper.py` (identity, LAN, modes, path rules, Crunchyroll shows, client-IP recording, the plain-HTTP destination check), using real `device_bindings` rows |
| `test_squid_conf_regressions.py` | `proxy/squid.conf.template` text: helper field counts equal the FORMAT macros plus the implicit `%DATA`, `CONNECT`-qualified step ACLs, intercept ports and no proxy auth, deny catch-alls, `Alt-Svc` stripped, `host_verify_strict off`, no client IP or version sent upstream |
| `test_haproxy_conf_regressions.py` | `sni-router/haproxy.cfg.template` and `sni-router/entrypoint.sh`: transparent `:3130` bind, ClientHello inspection, original-destination recovery, file-backed ACLs, client-IP spoofing to Squid, relay routing and marks, root-only admin socket, the stats page's own password, the LAN drop of Technitium's API port |
| `test_technitium_service.py` | `technitium/Dockerfile`, `technitium/entrypoint.sh` with `technitium/lib/` and the `technitium` compose service: hardening, volumes, first-start environment, no secret in compose, `.env.example` or `setup.sh`, healthcheck, image pin, first-start order, secrets never printed and handed only to Technitium's own process, the token and password functions run for real (from a file: Git for Windows' `sh -c` cuts a script at about 8 KB); the watchdog run for real against a stand-in server (stops at once on a server-only answer, after three missed probes, and kills a server that ignores TERM); `common/dns_layout.py` |
| `test_dashboard_tls_front.py` | `dashboard-tls/haproxy.cfg`, its `entrypoint.sh` and `docker-compose.yml`: one port for TLS and plain HTTP, redirect except the CA download, forwarded headers, TLS 1.2 minimum, CA key kept out, the dashboard trusting forwarded headers only from 127.0.0.1 |

### Controller

| File | Covers |
|---|---|
| `test_controller_filter_lists_sync.py` | `controller/filter_lists_sync.py`: compile into two files, unsupported regexes counted as skipped, versions kept or renewed, fetch failures, local and exception lists, removal, the schedule, `run_loop` |
| `test_controller_service_catalog_sync.py` | `controller/service_catalog_sync.py`: download then refresh, refresh after a failed download, the list loop runs it |
| `test_controller_dns_sets.py` | `controller/dns_sets.py`: set export, plain and regex entries, unchanged versions read no rows, rewrites, overrides, removal |
| `test_controller_active_scan.py` | `controller/active_scan.py`: stale-binding selection, the UDP nudge, never writing bindings, `run_loop` |
| `test_controller_arp_stall_detector.py` | `controller/arp_stall_detector.py`: incidents from frozen `sent_counters`, recovery, pruning, restarts |
| `test_controller_db_lock_fault.py` | `controller/health.py` waits out a transient SQLite lock instead of failing |
| `test_controller_desired_state.py` | `controller/desired_state.py`: which devices become ARP targets (ignored, inactive, orphaned, freshest binding) |
| `test_controller_discovery.py` | `controller/discovery.py`: `ip neigh show` parsing and the snapshot loop (one test runs the real `ip`) |
| `test_controller_dns_policy.py` | `controller/dns_policy.py`: schema-1 keys and the sections later sections fill, category sets exported and removed, quarantine first then rule order, version hashing, the writer, the version setting, `run_loop`, `main()`'s flags |
| `test_controller_dns_rules.py` | `controller/dns_rules.py`: `Match`, `PolicyRule`, every rule source on the contract household (quarantine included), eligible devices, category coverage, native frees |
| `test_controller_dns_rule_sources.py` | `controller/dns_rules.py`'s rule sources case by case, on the PolicyRule JSON: bump and splice denies, ECH strip, Always Allow, native frees |
| `test_router_watch.py` | `controller/router_watch.py`: one alert per changed router, only after two looks in a row; other failures, a failed push |
| `test_controller_gateway_keepalive.py` | `controller/gateway_keepalive.py` nudging the gateway through `active_scan.nudge()` |
| `test_controller_health.py` | `controller/health.py`: the `interception_runtime` singleton row, fail-open and repair-only reports, never raising |
| `test_controller_ipc_client.py` | `controller/ipc_client.py` against a socketpair worker: framing, faults, versions, concurrent calls, close |
| `test_controller_lease.py` | `controller/lease.py` heartbeat pacer |
| `test_controller_mdns_lookup.py` | `controller/mdns_lookup.py`: DNS wire encoding, PTR parsing, reverse lookup with a fake socket, pending-target selection |
| `test_controller_newcomers.py` | `controller/newcomers.py`: looking up devices arp-worker heard asking for the router, retries and limits |
| `test_controller_network_sweep.py` | `controller/network_sweep.py`: CIDR expansion and caps, enable/interval settings, "run now" requests and their events |
| `test_controller_offlan_purge.py` | `controller/main.py::_purge_offlan_discovery_junk()` |
| `test_dns_pinning_blocking.py` | DNS-pinned connections' blocking: the device and person switches, the allow-list's seed and checks, each report row's status and the Overview count |
| `test_nic_live.py` | Live NIC loss monitoring: parsing the poller's line (and that the poller still logs those fields), per-second differences with resets, following the log across a rotation, reading only while on, 24-hour retention, the hour limit and the collector check, flagging, the API and the Overview line |
| `test_controller_periodic.py` | `common/periodic.py::PeriodicTask` lifecycle and callbacks; `with_connection()` opens one connection on the loop's thread; `with_built()` builds once and retries a failed build on the same connection; `in_background()` runs its first round even when already stopped and logs a failed round |
| `test_controller_policy_state.py` | `controller/policy_state.py`: the authenticated, unauthenticated, bypass, quarantine and bump sets; the lockout overlay; pauses; skip-login groups; excluded IPs |
| `test_controller_readiness.py` | `controller/readiness.py` startup gate for the worker socket |
| `test_controller_reconcile.py` | `controller/reconcile.py` generation numbering |
| `test_controller_rtnetlink_listener.py` | `controller/rtnetlink_listener.py`: filtering real captured neighbour messages; the listener with a fake `pyroute2` |
| `test_controller_run_cycle.py` | `controller/main.py::run_cycle()` against a fake worker socket: healthy, repair-only, fail-open, rejected generations, the send-failure threshold |
| `test_controller_run_integration.py` | `controller/main.py::run()` end to end with real signals, threads and a restarting fake worker |
| `test_controller_sni_router_sync.py` | `controller/sni_router_sync.py`: ACL push to a fake HAProxy admin socket, the atomic list file, drift repair, the ECH divergence check, stats capture, health reports |
| `test_controller_technitium_sync.py` | `controller/technitium_sync.py`: desired settings, the comparison, only differing keys sent, web-service keys last, the `dns_server` bind event, `run_loop`, a cycle without a token file; `main()`'s flags and token file, never an environment token |
| `test_controller_technitium_versions.py` | the release list from GitHub's tags, its schedule, and the switch relay (`technitium_switch.py`) on a fake volume: builds, switches, the check after them, timeouts, rollbacks, rebuilds after an update, a controller restart mid-job, `main()`'s flags |
| `test_dns_contract.py` | the checked-in `tests/dns_contract/` matches the code; actions, match kinds and decision kinds covered; quarantine answers the box for every name |
| `test_sni_router_relay_prerequisites.py` | `controller/sni_router_sync.py::_check_relay_prerequisites()` with injected inputs |
| `test_borrowed_addresses.py` | internal #823: an address a device takes from another, silent one is quarantined, given back, and checked again |
| `test_mac_spoof_guard.py` | internal #39: held moves for Ignore/Bypass devices (`common/identity.py`), `controller/move_verifier.py`, quarantining the spoofing IP in desired state and policy |

### Dashboard public routes and old addresses

The classic interface's test file, `test_dashboard.py` (772 tests), was deleted with the classic interface before 2.0, after every test was matched to a replacement ([Classic-test parity](#classic-test-parity)). What survives of the server-rendered side:

| File | Covers |
|---|---|
| `test_public_routes.py` | `/blocked` (request button, none for an unapprovable reason, the requesting device's own denial only, the Kids Dashboard link, no-store and no framing), `/blocked/request-approval` (sets the flag, refused from another origin), `/ca-cert` without sign-in, `sw.js` (no-cache, `/static/` only, every installed asset exists) |
| `test_classic_redirects.py` | Every old classic page address redirects (302) to its page in the admin app with only the kept query keys; the rule list matches the table; `/` ignores the retired `ui_default` row; the manifest's `start_url`; the classic forms and downloads are gone |
| `test_service_helpers.py` | Pure rules once reached through `dashboard.py` aliases: pasted path/URL/domain parsing, `path_to_pattern`, raw-regex checks, MAC and assignment parsing, `format_days`, "Use another schedule" wall-clock ends |
| `test_health_views.py` | `services/health.dns_pinning_view()` |
| `test_db_devices_and_curated_grants_migrations.py` | Two `common/db.py` migrations that were tested in the classic file |

### JSON API

One file per `/api/v1` area, all using `signed_in` and `tests/api_factories.py`. Contract rules are in [Conventions](#conventions).

| File | Covers |
|---|---|
| `test_api_foundation.py` | JSON 401 without a sign-in prompt, JSON 404, no-store, JSON content type required before auth, cross-origin writes blocked, `/app/` 503 when unbuilt, `index.html` fallback with the SPA CSP, year-long caching of hashed assets, path traversal refused |
| `test_api_auth.py` | Sessions: cookie flags, only a token hash stored, the login rate limit and failed-login events, a Basic `Authorization` header opening nothing, CSRF, logout and replay, rotation, idle and 7-day expiry, session cap |
| `test_api_meta.py` | `/meta` and `/lookups/*`: origin resolution, entity pickers without password hashes, time zones |
| `test_api_no_secrets.py` | Every parameterless GET answers 200 and returns no `FORBIDDEN` field; a second test guards the route discovery |
| `test_api_events.py` | `/events`: newest first, UTC ISO timestamps, display cap |
| `test_event_sources.py` | every source the code records an event under has a plain name in `events.json`, and no name is left over |
| `test_api_health.py` | `/health`: runtime cards, staleness (sni-router at 90 s), relay problem, DNS pinning toggle, NIC baseline, UTC timestamps, no secrets |
| `test_api_users.py` | Users: list, detail, create, delete, bulk, CSV formula guard, password, pause/resume, shows, SafeSearch override |
| `test_api_local_names.py` | Local DNS names: list, add, refusals with their fields, duplicate 409, the reserved hostname, delete |
| `test_api_integrations.py` | The Crunchyroll integration: view, approve by URL or pick, remove |
| `test_api_domains.py` | Domains: filters, search, wildcard and regex checks, access as a whole replace, bulk actions, CSV, approve-page, paths |
| `test_target_sites.py` | A child's and a group's sites: named for them or a device of theirs, everyone's, always allowed; taking only them off one, and when that is refused |
| `test_sites_list.py` | The Rules page's Sites list: own rules and Always Allow in one, names, the person filter, a search that finds a site inside a group, paging, `only=rules` |
| `test_api_allowlist.py` | Global Always Allow entries and groups |
| `test_api_filter_lists.py` | Filter lists: the built-ins, add (public addresses only, unique, bounded), turn off and on, built-ins not removable, 404s, Update now, counts and errors; the Custom rules editor (the local lists, Check as the controller compiles, Save, bounds) |
| `test_custom_rules.py` | `CustomRulesList`: added once, found whatever its name, a free name when taken, compiled as the household's own |
| `test_api_blocked_services.py` | Blocked services API: the view, turning on (Everyone, notice), off and on again, unknown and dropped services, name taken, Update now, remote admin |
| `test_service_catalog.py` | `common/service_catalog.py`: the download's checks, each rule shape and skip reason, entries once each, a service's answer, the store, the download |
| `test_service_categories.py` | `common/service_categories.py`: turning on (names taken), off keeps targets and schedules, on again, the refresh (changed only, a dropped service keeps its entries, an off one isn't refilled) |
| `test_site_check.py` | "Can they open it?": the same answer as the child's own, each cause's rule and what "Allow for" offers, devices that differ, what makes an answer unsure, and that a check changes nothing in the database |
| `test_api_dns_explain.py` | `GET /dns/explain`: the session guard, a device's explanation, a bad name, a device without an address, an unreachable DNS server |
| `test_api_categories.py` | Categories: subscription URL checks, catalog, lookup, CSV, access (oversized categories), sync, domains |
| `test_api_schedules.py` | Schedules: window rules, CRUD, copy, bulk access, CSV, gaps and fallbacks |
| `test_api_overrides.py` | `/schedule-overrides`: minutes, until a time, until it starts on its own, refusals, cancel |
| `test_api_devices.py` | Devices: add and import, list, pending and dismiss, bypass/assign/ignore, pause (including the whole house), spoof clear, bulk, CSV |
| `test_api_groups.py` | Groups: detail, overrides, members, skip-login and ignore mode, pause |
| `test_activity.py` | Activity: sites grouped per person, each group's times, the sites with the most rows, their limits |
| `test_api_report.py` | The activity log: filters, routine and native toggles, bars, what blocked a row, show names, approve scopes, widening, dismiss |
| `test_api_technitium_versions.py` | Technitium versions: session and CSRF required, the view, a switch, field errors |
| `test_api_settings.py` | Settings: view without secrets, admin login and the sni-router outcome, CA upload/regenerate, backup/restore including the stored secrets, the two-step restore (preview, token, a stale token refused), filtering, network, sweep, household, stale devices, SafeSearch engines, resolver, protections |

### Services

`dashboard/services/` is mostly exercised through `test_api_*.py`. Dedicated files: `test_dns_explain.py` (`services/dns_explain.py`: request checks, the TCP lookup, the answer read back, list lines, rule features against the contract household), `test_dns_list_check.py` (`services/dns_list_check.py`: the caller's address, the 2 s limit, a category, a filter list, every other decision, a DNS server that doesn't answer, asked once), `test_health_summary.py` (`services/health.health_summary`: per-part status for Health > Overview and the sidebar counts), `test_technitium_versions.py` (`services/technitium_versions.py`: the view, a switch request and each refusal, Check for versions, Health's version line), `test_health_views.py`, `test_service_helpers.py`, plus `test_ui_links.py`, `test_youtube_audience.py` and `test_youtube_assets.py` in the groups below.

### Side servers and background modules

| File | Covers |
|---|---|
| `test_block_page_server.py` | `dashboard/block_page_server.py` on port 0: the 403 page, host display, `access_log` rows (known device, placeholder), the OptiGate-hostname info page; the port-443 landing server's logging of refused handshakes (one line, no traceback) |
| `test_captive_portal_server.py` | `dashboard/captive_portal_server.py` on port 0: the login page, authenticating the device by source IP, naming it, pause refusals, rate limits per IP and per account, events, body-size and idle limits |
| `test_dashboard_tls.py` | `dashboard/dashboard_tls.py` with the real `openssl`: names, issuance, reissue triggers, file mode |
| `test_dns_report_sync.py` | `dashboard/dns_report_sync.py`: the DNS App's event files into `access_log` rows (per reason), skipped lines and kinds, file lifecycle and limits, one transaction per file and a lock putting the rest off, binding refresh, its count files into `traffic_counts` (kinds, names, skipped lines, counted once), retention including `traffic_counts`, the loop |
| `test_schedule_fallback.py` | Fallback schedules (`common/schedule_eval.py`) and coverage gaps and their events (`dashboard/schedule_coverage.py`) |

### Database, migrations and seed data

Each additive-column file has the same three tests: a fresh DB has the column, `_migrate()` adds it to an older DB without losing rows, and running it twice is a no-op.

| File | Covers |
|---|---|
| `test_category_domains_version.py` | `categories.domains_version`: every writer of category entries renews it; the migration, restore and seed |
| `test_db_adguard_allowlist_migration.py` | The `adguard_allowlist` table family and `access_log.block_source`; porting old category overrides |
| `test_db_users_safesearch_migration.py` | `users.safesearch` on fresh and upgraded DBs, with its CHECK |
| `test_db_filter_lists_skip_columns_migration.py` | `filter_lists.skipped_by`, `excluded_count` |
| `test_db_category_service_migration.py` | `categories.service_id`, `service_enabled`, `idx_categories_service`; the `service_catalog` table |
| `test_db_category_subscription_hash_migration.py` | `categories.last_subscription_hash` |
| `test_db_crunchyroll_paths_migration.py` | Data repair: removing two blanket Crunchyroll path rules, keeping admin-added ones |
| `test_db_retired_dns_settings_migration.py` | The settings rows the move from AdGuard left are deleted once, the live alert row stays, and a restore doesn't bring them back |
| `test_db_device_authentication_backfill.py` | Backfilling `devices.is_authenticated` for devices already assigned |
| `test_db_device_bindings_hostname_migration.py` | `device_bindings.hostname` |
| `test_db_domains_protected_migration.py` | `domains.protected` |
| `test_db_init_once.py` | `db.init_db_once()` skipping a schema this process already set up |
| `test_db_covering_indexes.py` | internal #360: Activity's and the Watch page's queries read only `idx_access_log_period` / `idx_yt_videos_visible` (traced from the real page code, then `EXPLAIN QUERY PLAN`); an upgraded database swaps `idx_access_log_ts` for them; Activity totals equal its bars; a Watch page in sorted order |
| `test_db_migration_concurrency.py` | `_migrate()` under `BEGIN IMMEDIATE`: two connections racing a missing column never crash |
| `test_db_schedule_windows_migration.py` | Moving each schedule's window into `schedule_windows` without cascade-deleting children; `groups.bypass_login` |
| `test_db_sni_router_health_columns_migration.py` | The sni-router columns of `interception_runtime` |
| `test_seed_idempotent.py` | `defaults/seed_defaults.py`: idempotent counts, tombstones, protected infrastructure domains, the Crunchyroll domain and paths, category sources |

### Backup

| File | Covers |
|---|---|
| `test_backup.py` | `common/backup.py`: export shape, the settings allowlist, full-replace restore with FKs intact, binding relinking, format versions 1 to 3, exhaustiveness of tables and settings, and secrets: every credential setting classified, none in the export, restore with and without them; integration switches: format 8 on and off round trips, a damaged stash, older formats, and the restore preview held to what a real restore flips |
| `test_kept_phones.py` | `common/kept_phones.py`: a restore on their own box leaves managed phones' keys, tunnel and live settings alone, with or without their device in the backup; another box's backup replaces them, and the preview says so; a failed restore changes nothing |
| `test_secret_envelope.py` | `common/secret_envelope.py`: round trips, wrong passphrase, tamper detection, header bounds; and `docs/security/decrypt_backup.py` opening what the product wrote |
| `test_stored_secrets.py` | `common/stored_secrets.py`: the stored secrets (the YouTube key, the alert keys, ...) encrypted in the database, the key file, failing closed, conversion and rollback, and that no code reaches those settings any other way |
| `test_backup_youtube.py` | Formats 4 and 5: YouTube approvals, per-person options and the block list |

### YouTube

| File | Covers |
|---|---|
| `test_integration_registry.py` | `common/integration_registry.py`: the entries, the YouTube entry's literals against `yt_policy`, household and per-person state for YouTube and Crunchyroll, an unknown key raising, the kids' Home tiles |
| `test_integration_switch.py` | `common/integration_switch.py`: a fresh install has every integration off and no rows; switching on creates the defaults; **off is identical to never installed** (domain tables, DNS deny rules, sni-router's list; every managed integration); the proxy treats an off Crunchyroll as an unconfigured site; off then on restores edits, deleted rules and assignments exactly; never both live and stashed; defaults new in a release; a person's switch; the first value on upgrade (with shows, with only the old seeded row, decided once); the switch after a restore |
| `test_yt_policy.py` | `common/yt_policy.py`: household and per-person switches, DNS deny hosts (never a YouTube Kids host), the embed domain row, approvals and `decide_video()`, Watch origins, the block list |
| `test_yt_urls.py` | `common/yt_urls.py`: embed-host request classes including fail-closed shapes; channel and video link parsing |
| `test_yt_api.py` | `common/yt_api.py`: key in a header only, the Pacific quota day, unit and search allowances, error mapping, batching, the Shorts probe |
| `test_authz_youtube.py` | `proxy/authz_helper.py`'s YouTube branch through `decide()`: Referer gate and its log line (origin only), `describe_referer()`, per-video decision, one lookup, fail-closed, stats requests, the `yt_restricted_mode` row (both rows, verdict unchanged, embed page only, unresolved names change nothing) |
| `test_yt_restricted.py` | `common/yt_restricted.py`: Restricted Mode addresses looked up in the background, kept 6 h, a failed name keeps its old answer and is retried after 10 min, nothing said until answered |
| `test_site_dns.py` | The DNS contract every site integration meets (`dns_rules.SiteRules`), for each registered one and a made-up one: denied only on a switched-on person's devices the proxy can't decrypt, never through the bump hard deny; `Site.denied_hosts` on all of that person's devices and nobody else's |
| `test_controller_yt_dns_rules.py` | YouTube DNS rules in `controller/dns_rules.py` (`EmbeddedPlayerRules`) and `common/yt_block.py::block_reason()` |
| `test_controller_yt_sync.py` | `controller/yt_sync.py`: channel sync, paging, refresh, pruning, quota warnings, slow-down, run now |
| `test_api_youtube.py` | `/api/v1/integrations/youtube`, with `yt_api` operations monkeypatched |
| `test_watch_api.py` | `/watch` and `/watch/api/v1` (`dashboard/watch_page.py`, `services/youtube_watch.py`), the test client's 127.0.0.1 bound to a Curated kid's device; `/videos/<id>/problem` (own device, window, a later normal embed ends it) |
| `test_youtube_audience.py` | `services/youtube_audience.py`: kids removing items from their page; the admin's list of approvals nobody watches |
| `test_youtube_live_requests.py` | internal #310: a kid's on-request look for live streams (reuse, daily cap, quota guard, not for a channel they lack or a blocked one), asking for one stream or all of them, the parent's `approve_video` / `approve_live` and who it reaches, the waiting order, expiry, live per person on the Watch page and in the proxy, the person page, and the upgrade (copied scope, `yt_requests` rebuilt) |
| `test_youtube_assets.py` | `services/youtube_assets.py`: the IFrame API mirror rewrite and keeping the last good copy |
| `test_db_youtube_schema.py` | `yt_*` tables and columns on fresh and upgraded DBs; channel cascade |

Full feature map: [YouTube](../features/youtube.md).

### Host services and scripts

| File | Covers |
|---|---|
| `test_db_sidecar_ownership.py` | `docker-compose.yml` and the Dockerfiles: every service that mounts `optigate_config` runs as `proxy` or as root with `CAP_CHOWN`, so the database's `-wal`/`-shm` files stay writable by uid 13; the proxy entrypoint runs its Python as `proxy` |
| `test_setup_script.py` | `setup.sh`: every unit, script and drop-in installed; every compose variable in `.env.example`; firewall ports; a run cut short, a start that fails; functional runs with fake `docker`, `ip`, `systemctl`, `ufw`, `curl` on `PATH` |
| `test_nic_tuning_script.py` | `nic-tuning/optigate-nic-tuning.sh` and its unit |
| `test_diagnostic_poller.py` | `diagnostic-poller/optigate-diagnostic-poller.sh`, its unit and sysusers file, and `dashboard/diagnostic_poller_status.py` |
| `test_path_probe.py` | `diagnostic-poller/optigate-path-probe.sh` and its unit |
| `test_host_tuning_status.py` | The poller's `tuning` report and `dashboard/host_tuning_status.py` |
| `test_device_performance.py` | The poller's `device` report and `dashboard/device_performance.py` |
| `test_ipv6_watch.py` | `diagnostic-poller/optigate-ipv6-watch.py` (loaded by path) and `dashboard/ipv6_watch.py` |

See [Host services](../server/host-services.md).

### Publishing


`test_no_adguard_runtime.py`: AdGuard Home stays gone. No runtime module imports its code, compose names no `adguard` service or volume, the retired settings rows are named only where they are deleted, and AdGuard is named only where its name outlives it (the kept names, the record of what outlives AdGuard and why; [DNS filtering](../features/dns-filtering.md#names-that-outlive-adguard)). It scans `git ls-files`, so stage a new file by path before running it.

### Redirect, i18n and image cross-checks

| File | Covers |
|---|---|
| `test_ui_links.py` | `services/ui_links.py` old-classic-address-to-SPA mapping and kept query keys; every redirect rule has a target |
| `test_i18n_server_codes.py` | Every code in `dashboard/services/*.py`, `dashboard/webapi/*.py`, `common/dns_resolver.py` (`ResolverSettingsError`) and `common/dns_protections.py` (`ProtectionSettingsError`) has English in `server.json` using only params it sends; every report reason is in `report.json` |
| `test_diagnostic_patterns.py` | `spa/src/i18n/diagnosticPatterns.json` recognises every dashboard-side diagnostic message, with text in `health.json` |
| `test_technitium_pins.py` | the fetch script takes the Technitium version `technitium/Dockerfile` runs, with its archive checksum and release commits, and no Docker; the digest-pinned `plugin-build` stage; `install_plugin` before any start; the watchdog line; the probe healthcheck; `.dockerignore` keeps `dns-plugin` outputs out; the bundled version equal in the image, `versions.json` and the fetch script; `versions.json`'s one-line releases; the image's plugin build id; every switch installs its plugin first |
| `test_technitium_builder.py` | the `technitium-builder` service and image (unprivileged, its volume only, the plugin stage's inputs), the shared shell functions, and `build-version.sh` against stub `curl`, `git` and `dotnet`: archive builds, a checksum mismatch or failed download that fails with a hint and never falls back, requested source builds, refused archives (links, `..`, absolute paths), the floor, pruning, the plugin build id |
| `test_technitium_version_switch.py` | `technitium/entrypoint.sh`'s versions (`technitium/lib/versions.sh`, `switch.sh`) against stub `dotnet` and `dig`: selection, sealing, the runtime check, `needs_build`, the start-up guard, a switch with a rollback and a stop, snapshots |
| `test_dashboard_dockerfile.py` | every imported local module and the `services`/`webapi` packages; the SPA stage (digest-pinned Node, lockfile-only install, age gate copied before install); `.dockerignore` excludes `.env`, `.git`, `node_modules`, `spa/dist`, `spa/e2e/.auth` |

## Go tests

22 test files, about 172 tests (tunnel-manager's are in [its server doc](../server/tunnel-manager.md)). Each runs in its own package; fakes replace every OS dependency.

### arp-worker

| Package / file | Covers |
|---|---|
| `cmd/pp-arp-worker/main_test.go` | `HandleReplaceTargets`: rejects the gateway, self and broadcast targets; accepts ordinary ones; rejects the whole generation when the gateway MAC can't be resolved or doesn't match; a malformed gateway is a fault. Uses `fakeSender` |
| `internal/ipc/dispatch_test.go` | Op routing (`replace_targets`, heartbeat, shutdown, unknown op, malformed shutdown) with `fakeHandler`, no socket |
| `internal/ipc/server_test.go` | A real Unix socket: `Notify` reaches the connected client, errors without one, forgets the encoder after a disconnect |
| `internal/worker/lease_test.go` | `LeaseMonitor`: expiry after missed heartbeats; a late heartbeat doesn't revive it |
| `internal/worker/safety_test.go` | `ValidateTargets` rejecting gateway/self/broadcast/multicast/bypass targets, bad MACs and non-host IPs; `BroadcastAddr` |
| `internal/worker/worker_test.go` | `RunResponder` (poisoned target, out-of-scope requester, full duplex, forged requester MAC, read errors, cancel) and `ApplyGeneration` (own MAC, overlap, corrective ARP for leaving targets, send-failure reporting and the consecutive-failure counter, shutdown waiting for a corrective pass) |

### nftables-manager

| Package / file | Covers |
|---|---|
| `internal/policy/conflict_test.go` | `ResolveConflicts`: the most restrictive set wins (quarantine > unauthenticated > authenticated > bypass), bump kept only when authenticated, sorted output |
| `internal/policy/reconcile_test.go` | `Reconcile`: per-set add/remove diffs, bump independent of authenticated, no-ops |
| `internal/dbsource/sqlite_test.go` | `Store.ReadPolicy` and `Store.WriteHealth` on a throwaway SQLite file (pure-Go `modernc.org/sqlite`): missing row or NULL is `ErrNoDesiredPolicy`, fail-open never advances last-healthy, a brief lock is waited out |
| `internal/dbsource/pinning_test.go` | `Store.ReadPinningMode`, `Store.WritePinningReport` snapshot semantics |
| `internal/dbsource/snat_settings_test.go` | `Store.ReadSNATSettings` |
| `internal/dnspin/learner_test.go` | DNS answer parsing (A after CNAME, HTTPS hints, failed lookups), unreadable packets, and pinning and counting over UDP and TCP |
| `internal/dnspin/tcpstream_test.go` | DNS over TCP put back together: messages split or joined anywhere, resent segments, connections kept apart, a missed segment, the cap on unfinished replies |
| `internal/nft/fault_test.go` | Fault injection with `knftables.NewFake`: `ReadActual`/`ApplyDiffs` propagate errors instead of panicking (knftables' `Run` is atomic, so the loop simply retries next cycle); baseline idempotency, teardown, repair; baseline rules (DNS-over-TLS redirect, QUIC drop for bump devices, the self-IP exception and its ordering, forwarding marks); the Docker user-chain exception |
| `internal/nft/conntrack_test.go` | Conntrack flushes against a fake `conntrack` shell script prepended to `PATH`: success, no match, real failure, missing binary, which reclassified IPs are flushed |
| `internal/nft/cycle_cost_test.go` | What a tick costs the kernel: the baseline check lists the table twice and no set's elements, and still notices each missing set, chain, map, rule or the table; `ApplyPinning` skips an unchanged state with nothing to refresh, but not the guard refresh, a changed state, a DNS server swap or the state after `EnsureBaseline` |
| `internal/nft/pinned_test.go` | DNS-pinning objects and rules (report-only never drops), `ApplyPinning` modes, `PinAddresses`, `parseUnpinnedJSON`, `ReadUnpinned` |
| `internal/nft/snat_test.go` | The SNAT rule and chain: enable/disable, idempotency, reconverging after a restart, a failed run is not cached |
| `internal/nft/unseen_test.go` | Unseen-sender sets and rule, `ApplyLANNets`, `ReadUnseen`, `UnseenNudger` pacing and retry, gateway exclusion, `ValidGatewayIP` |

### gocommon

| Package / file | Covers |
|---|---|
| `boxaddr/boxaddr_test.go` | `FromDashboardURL`: IPv4 hosts with and without a port, https, loopback; a hostname, an IPv6 literal, an empty or malformed URL give none |
| `netrange/netrange_test.go` | Every non-public range parses; `NonPublicIPv4` returns a copy; the nft set text |

The `DOCKER-USER` rule (`dockeruser`) is tested through nftables-manager's `fault_test.go` and tunnel-manager's `rules/plan_test.go`.

### Capabilities and platform

- No Go test needs root, `CAP_NET_ADMIN` or `CAP_NET_RAW`. The ARP sender is an interface (`fakeSender`), nftables goes through knftables' in-memory Fake, and `conntrack` is a script on `PATH`. CI's `go` job runs as an ordinary user.
- The tests compile only on Linux. `internal/nft`'s `Manager` lives in `knftables_adapter.go`, `internal/ipc` depends on `peercred_unix.go`, and `cmd/pp-arp-worker` imports `internal/arpio`, all `//go:build linux`. Run them in CI, WSL or a Linux VM.
- Real-kernel behavior is checked by hand. `phase3/nftables-manager/README.md` documents a `docker run --cap-add=NET_ADMIN` bootstrap check against real `nft`; the live ARP and nftables checks are in the [G1 runbook](../server/g1-runbook.md). See [Interception](../server/interception.md).

## DNS plugin tests (C#)

`dns-plugin/tests/`, xUnit v3, one `*Tests.cs` per area. `dotnet test dns-plugin/OptiGate.Dns.sln -c Release` runs them all, as CI's `dotnet` job does. No test needs a running Technitium. `OptiGate.Dns.App.Tests` compiles against the DLLs of the Technitium version the image runs, in `dns-plugin/refs/` (`sh dns-plugin/tools/fetch-technitium-refs.sh`: Technitium's release archive, or a source build at the release's commits if that fails; `TECHNITIUM_REFS_FROM_SOURCE=1` forces the build).

### OptiGate.Dns.Core.Tests

| Class | Covers |
|---|---|
| `PolicySnapshotTests` | `policy.json` schema 1: every key read strictly; each malformed policy refused with `PolicyFormatException` |
| `PolicyEngineTests` | the decision order, step by step |
| `ExplainQuestionTests` | the explain query's name: name, type, client, refused spellings |
| `ExplainAnswerTests` | the TXT strings: order, escaping, 255-byte strings, the item limit, errors |
| `ExplainTests` | `Explain` gives `Decide`'s decision for every contract case, and the step and sources for the cases it names; filter-list entries and regex rules |
| `QueryMatchesTests` | steps 6 and 7: which deny names the reason and the category, and that a soft block never shows the block page |
| `NameHashTests` | the name hash, against the same golden values as `tests/test_hashed_set.py` |
| `HashedSetFileTests` | .hset files: header and order checks, lookups |
| `SetCacheTests` | sets shared between policies and released after their last use |
| `CategoryIndexTests` | category hits, an entry's exceptions, big categories yielding to a bypass |
| `ValueTypeTests` | `ClientAddress` (which clients are the box, IPv4-mapped addresses unmapped), `QueryName`, `QueryTypes` |
| `ContractTests` | every case in `tests/dns_contract/decisions.json` gets the Python reference's decision; the household list's answer-address rule |
| `FilterListIndexTests` | step 11: suffix, exact and regex rules, precedence across lists, the deciding list, skipped regexes, answer addresses, the steps before it |
| `FilterListRulesFileTests` | `.rules` files: rules with line numbers, missing files and other headers refused, malformed lines, CRLF |
| `SafeSearchIndexTests` | exact SafeSearch hosts, only for the clients SafeSearch applies to |
| `LocalNameTests` | local-name lookup (exact entries, the nearest wildcard, the first entry for a name) and decision step 9 |
| `AnswerAddressTests` | an answer's address unmapped, and which ranges count as private |
| `ProtectionSettingsTests` | the protections block parsed strictly; which names an exception covers |
| `PolicyStoreTests` | `policy.json` polling: the first load, a missing or refused file (the policy in force stays, `PolicyError` says why), a swap on change, the same version keeping its engine |
| `EventSpoolTests` | event lines in the contract's shape, the once-a-minute dedupe, file rotation (2 s or 500 lines), the 2,000-file cap, the bounded queue counting drops |
| `StatusWriterTests` | `status.json`: every contract field in order, replaced without a leftover temporary file |
| `PluginCountersTests` | each answer kind counts into its own `status.json` counter |
| `TrafficCountsTests` | Activity's counts files: allowed = lookups less blocks, never below 0; each block's reason, category and list; the 20,000-key cap and its dropped line; files of at most 1,000 lines under 1 MiB; a failed write kept; the 2,880-file cap; dispose writes what is left |

### OptiGate.Dns.App.Tests

| Class | Covers |
|---|---|
| `ResponseFactoryTests` | every answer the plugin gives: RCODE, records, TTL and Tag per decision; the probe's TXT |
| `ExplainQueryTests` | the explain query: box only, one TXT record with TTL 0, no event |
| `SafeSearchAnswerTests` | the SafeSearch answers: the CNAME and the target's records, TTLs, other types empty, a failed lookup SERVFAIL |
| `LocalAnswerTests` | the Local answers of `ForAsync`: A records, other types empty, alias chains, SERVFAIL for a long chain, a loop or a failed lookup |
| `AnswerPipelineTests` | the answer steps: each sees the previous replacement, box and unresolved answers pass, the context, a failing step answers SERVFAIL |
| `FilterListAddressStepTests` | an answer at a listed address becomes the list's block with one event; exceptions, bypasses, CNAME chains, answers without A records |
| `AaaaFilterStepTests` | the AAAA filter step: devices only, the A lookup, a failed or dropped lookup withholds, a timeout reaches the pipeline |
| `RebindingStepTests` | the rebinding step: the ranges, local names and exceptions spared, partial removal, the event |
| `AnswerProtectionTests` | both steps through `App.PostProcessAsync`: wired in order, the box untouched, a failing step SERVFAIL |
| `AppTests` | the Technitium hooks on a real `App`: box clients, blocking, the probe, SERVFAIL on errors and without a runtime, the query logger's events |

## SPA unit and component tests

### Setup

`spa/vitest.config.ts` merges `vite.config.ts` (so the `@` alias resolves) and sets:

| Setting | Value |
|---|---|
| `environment` | `jsdom`, URL `http://localhost/app/` (matches the router basename) |
| `setupFiles` | `./src/test/setup.ts` |
| `include` | `src/**/*.test.{ts,tsx}` |
| `restoreMocks` | `true` |
| `testTimeout` | 15 000 ms (MUI forms under coverage instrumentation) |
| coverage | provider `v8`, over `src/**/*.{ts,tsx}` except tests, `src/test/**`, `src/main.tsx`, `src/watch/main.tsx`, `*.d.ts` |

Coverage thresholds (`yarn coverage` and `yarn verify` fail below them). Pages are held to "every parity item tested" instead of a percentage.

| Path | Lines | Branches |
|---|---|---|
| `src/components/**` | 70 % | 60 % |
| `src/hooks/**` | 70 % | 60 % |
| `src/datetime/**` | 70 % | 60 % |
| `src/auth/**` | 70 % | 60 % |
| `src/watch/**` | 70 % | 60 % |

`spa/src/test/setup.ts` loads `@testing-library/jest-dom/vitest`, i18n and the auth store. It starts the MSW server with `onUnhandledRequest: 'error'`, and after each test runs `cleanup()` (Vitest globals are off, so nothing registers it automatically), resets MSW handlers and the Zustand stores (`auth`, `notice`, `confirm`, `ui`), and clears `localStorage`.

| Helper | File | Use |
|---|---|---|
| `server` | `spa/src/test/msw/server.ts` | `setupServer(...handlers)`; override per test with `server.use(...)` |
| `handlers`, `session`, `meta` | `spa/src/test/msw/handlers.ts` | Defaults every test gets: a signed-in admin (`/api/v1/auth/session`), `/api/v1/meta`, empty `/api/v1/lookups/entities`, `/api/v1/lookups/time-zones`, a null `/api/v1/lookups/origin` |
| `renderWithRouter(routes, initialEntry, { signedIn })` | `spa/src/test/renderWithProviders.tsx` | A memory router with QueryClient, theme, `Notifier` and `ConfirmDialog`; signs the session in by default |
| `renderPage(element, { path, pattern })` | same | One page at a path; `pattern` supplies route params |
| `makeTestQueryClient()` | same | No retries, `staleTime: 0` |
| `renderWatch(element)` | `spa/src/test/renderWatch.tsx` | The Watch app's providers: no router, no admin session |

### Test files

| Folder | Files | Covers |
|---|---|---|
| `src/auth/` | `LoginPage.test.tsx`, `authStore.test.ts`, `safeNext.test.ts` | Sign-in and the `?next=` target (never off-site), CSRF header on writes only, safe redirect targets |
| `src/components/` | `AccessSelector`, `AppLink`, `BackLink`, `CheckName`, `ConfirmDialog`, `CoverageGapsHint`, `DataTable`, `Notifier`, `ShiftModeForm`, `Timestamp` (`.test.tsx`); `tableSearch.test.ts`, `tableSort.test.ts` | Shared building blocks: access chips and Everyone; router links; `?from=` back links; confirm promise; table sort (IPs numerically, missing values last), search syntax (words, `OR`, quotes, minus), select-all; toasts of translated codes; household-zone timestamps; Check a name's card and dialog (the request for each kind of asker, the decision, its list lines) |
| `src/components/shell/` | `SideNav.test.tsx` | Pending count, red and amber Health marks, YouTube request mark, phone menu, collapse |
| `src/datetime/` | `format.test.ts`, `locale.test.ts` | Household-zone formatting, local-day buckets, elapsed time; formatting locale from the browser |
| `src/hooks/` | `hooks.test.tsx` | `useActionMutation` (toast, CSRF, invalidation), `useListParams`, `useServerFieldErrors` |
| `src/i18n/` | `translateDiagnostic.test.ts`, `useServerText.test.tsx` | Every diagnostic pattern has an example and English text; server codes, fallbacks, params, `*_at` timestamps |
| `src/pages/<area>/` | `categories/CategoriesTab`, `categories/CategoryDetailPage`, `devices/DevicesPage`, `devices/DevicesPages`, `devices/away/AwayTab`, `domains/SitesTab`, `domains/DomainDetailPages`, `events/EventsPage`, `health/HealthOverview`, `health/HealthPage`, `integrations/CrunchyrollPage`, `integrations/youtube/YouTubePage`, `integrations/youtube/YouTubeKeyHelpPage`, `report/ActivityPage`, `rules/RulesPage`, `schedules/SchedulesPages`, `settings/SettingsPages`, `settings/FilterListsCard`, `settings/DnsVersionCard`, `users/UsersPage`, `users/UserDetailPage` (`.test.tsx`) | Each page: rendering from the API, the exact request it sends, confirmations, notices and field errors, empty and deleted states |
| `src/schedules/` | `windowLabel.test.ts` | Day and window labels; `gapLabel`, a port of `schedule_coverage.describe` |
| `src/watch/` | `WatchApp.test.tsx`, `VirtualVideoGrid.test.tsx`, `PlayerDialog.test.tsx`, `format.test.ts`, `links.test.ts`, `player.test.ts` | The Watch app's tabs, paged lists, requests, removal and search; the virtual grid's paging and announcements; the player's events and resume; durations; safe links; the IFrame API loader |

## SPA end-to-end tests

### Configuration

`spa/playwright.config.ts`:

| Setting | Value |
|---|---|
| `testDir` | `./e2e` |
| `workers` / `fullyParallel` | `1` / `false`: one shared backend database |
| `baseURL` | `http://127.0.0.1:$E2E_PORT/app/`, default 8799. A second checkout on the same computer sets another port, so each tests its own build |
| `trace` / `screenshot` | `retain-on-failure` / `only-on-failure` |
| `contextOptions.reducedMotion` | `reduce`: the theme (`spa/src/theme/theme.ts`) then drops every transition, so nothing is still moving when a spec acts on it |
| `webServer.command` | `yarn build && python ../dashboard/e2e_server.py`, env `E2E_PORT` (as above), `E2E_SEED=watch`, timeout 180 s, never reused: a port already in use is an error |

| Project | Device | Notes |
|---|---|---|
| `setup` | | `e2e/global.setup.ts` signs in once and saves `e2e/.auth/admin.json` (gitignored and dockerignored) |
| `desktop` | Desktop Chrome | uses the saved session; depends on `setup` |
| `phone` | Pixel 7 | uses the saved session; depends on `setup`; specs open the menu when `isMobile` |

`spa/tsconfig.e2e.json` puts the specs and the config under `tsc -b`, so `yarn typecheck` and `yarn lint` cover them.

### The e2e server and its seeded data

`dashboard/e2e_server.py` puts `common/` and `dashboard/` on `sys.path`, uses a new `mkdtemp` directory for the database and CA, serves `spa/dist`, forces `LOCAL_NETWORK` empty, and serves `dashboard.app` with waitress (4 threads) on `127.0.0.1:$E2E_PORT`. It never calls `dashboard.main()`. Seed functions insert rows the API cannot create:

- `watch` runs once at start, when `E2E_SEED` names it.
- `report` and `old-device` run when a spec asks: `seed(page, what, tag)` in `e2e/helpers.ts` posts to `/e2e-only/seed/<what>`. Each call makes new rows under the spec's own label, so a retry or a second run never meets rows an earlier attempt used.
- `/e2e-only/forget-failed-logins` clears the admin login limiter for the caller's address (`events.spec.ts` fails a sign-in on purpose).

The `/e2e-only/` routes exist only in this launcher.

| Seed | Rows | Used by |
|---|---|---|
| `report` (on request) | A user `rep-<label>` and three `access_log` rows under `*.<label>.e2e.example`: blocked (`domain_not_assigned`), allowed (`user_domain`), and a blocked row with `approval_requested_at` set | `report.spec.ts` |
| `old-device` (on request) | One device labelled `E2E old tablet <label>` whose only binding was last seen 90 days ago | `settings.spec.ts` (outdated-device cleanup) |
| `watch` (at start) | A Curated user with search on; an authenticated, bump-enabled device bound to `127.0.0.1` (the browser); one channel approved for everyone with two videos, a Short and a 150-video back catalogue (several pages); one saved search result; a placeholder API key; `yt_enabled` on; today's quota and search allowance marked used up; a stub IFrame API stored as the two `yt_assets` scripts | `watch.spec.ts`, `youtube.spec.ts` |

The quota rows and the stub player mean the Watch flows play, search and ask without contacting YouTube.

### Keeping the e2e suite reliable

A red e2e run must mean something is wrong. Do not re-run CI until it passes; find the cause from the uploaded `playwright-report` (trace, screenshot, page snapshot). Rules every spec follows:

- **Name what you create with `runTag(testInfo)`** (`e2e/helpers.ts`): the project name plus six random digits. Desktop, phone, a failed attempt and its retry all share one database, so a fixed name makes the retry fail on "already exists" and hides the first failure.
- **Never depend on rows another attempt may have used.** Rows the API cannot create are seeded on request under the same label (see above).
- **Assert on your own rows only.** Counts and messages that include what other attempts left behind use a pattern (`/^Removed \d+ devices?\.$/`).
- **No motion.** The suite runs with reduced motion and the theme drops every transition. The two failures of October 2026 were a tap on a button inside a section that was still sliding open: the tap missed, nothing was submitted, and the spec then waited for a toast that never came. `shell.spec.ts` checks that transitions really are off.
- **A failed sign-in made on purpose** is followed by `/e2e-only/forget-failed-logins`, or by a successful sign-in from the same context, so repeats cannot lock the admin login (5 failures a minute).

Check a new or changed spec by repeating it: `yarn e2e e2e/<area>.spec.ts --repeat-each=10`. It must pass every time against the same server.

### Specs

| Spec | Covers |
|---|---|
| `e2e/shell.spec.ts` | Not-found page and axe in light and dark mode; transitions are off under reduced motion; the old classic addresses open their pages here and no "Classic interface" link is offered; with its own empty session: redirect to `login?next=`, wrong password, `og_session` `HttpOnly` + `SameSite=Strict`, sign out, then `/api/v1/meta` is 401 |
| `e2e/home.spec.ts` | Home with a seeded child (`seed_home`): phone time and more of it, an alert counted but not quoted, apps approved together, time and site requests answered, pause and resume, no sideways scrolling, search to the child; axe in light and dark |
| `e2e/phone-tables.spec.ts` | At 360 px wide (phone project only), no page is wider than the screen and no table scrolls sideways: Devices, Children, Sites, Categories, Schedules, Report; on Rules > Categories a row's tick box is clear of its name, and ticked rows pass axe in light and dark (both sizes) |
| `e2e/child.spec.ts` | A seeded child's page (`seed_home`): what waits, answered row by row with the count going down, phone time, pause and resume, a message; the devices and account tabs; a schedule and a site added for a child and taken away again; an app limited, another not allowed, and the whole phone's time; no sideways scrolling |
| `e2e/users.spec.ts` | Add a child on the Children page, pause and resume them there, their password, approve and remove a Crunchyroll show (named, so no lookup runs), delete them on their Account tab; the old `/users` address opens the page |
| `e2e/events.spec.ts` | A failed login from an anonymous request context appears under System > Events; client-side search; the old `/app/events` address |
| `e2e/health.spec.ts` | Overview tiles (filtering is not running in e2e), banner links, detail-page anchors, the host page |
| `e2e/integrations.spec.ts` | Crunchyroll off shows the setup card; turning it on through the popup (Agree); the sidebar says On; approve a show (which switches the person on) and remove it; a person's switch off through its popup |
| `e2e/domains.spec.ts` | Filter by person, add a wildcard domain, switch to bump, add and remove a path from a pasted URL, bulk access, delete; an Always Allow entry in a new group, rename, delete the group |
| `e2e/categories.spec.ts` | A manual category (no subscription URLs), one and pasted domains, search, remove, block for a kid, cross-category lookup, delete |
| `e2e/schedules.spec.ts` | Two windows, categories surviving a lockout save, copy, shift mode now and cancel, delete |
| `e2e/devices.spec.ts` | Add a device, bulk-assign it to a group, the group's sign-in setting, remove it from the group, delete the group, pause and resume, not filtered and filtered again; then its own page: a new name, filtering, delete |
| `e2e/report.spec.ts` | Seed a kid's rows, filter to that kid and to blocks, the other two parts, allow a block, see it on Domains; the lookups from their old address |
| `e2e/settings.spec.ts` | Sub-pages, a network field error then save and reset, the catalog toggle, forced dark appearance, outdated-device cleanup, a full backup (passphrase checks, a wrong then the right admin password), then restore of the same file: refused without its passphrase, then the popup of switch changes and Agree |
| `e2e/watch.spec.ts` | `/watch` without an admin session: greeting, canonical-address link, play in the dialog, scrolling the 150-video back catalogue to its end (desktop and phone), saved search results, ask to watch, My requests |
| `e2e/youtube.spec.ts` | People, usage and the Watch address on the YouTube page; the API key help page; declining a kid's request with a note |

Helpers in `spa/e2e/helpers.ts`: `expectNoA11yViolations(page)` runs axe with `wcag2a`, `wcag2aa`, `wcag21a`, `wcag21aa` and fails listing each violation with its elements and fix summary; `apiPost(page, path, body)` calls `/api/v1` as the signed-in admin with the CSRF token, to set up data. Every spec checks a11y on the pages it visits. Specs close each toast before the next axe run, because a fading toast's blended colours fail contrast.

## Classic-test parity

An audit table (the internal planning notes) lists every test that was in `tests/test_dashboard.py` (772 rows, plus 9 added after the audit) with a class and its replacement:

| Class | Meaning | Needed before the classic test could go |
|---|---|---|
| R (rule) | Business rule, validation or DB effect through an HTML route | An API or service test asserting the same rule |
| H (HTML) | Markup only | A Vitest or Playwright test of the same behavior, or a recorded deliberate change |
| A (auth/CSRF/headers) | Basic auth, rate limit, Origin check, frame headers | An API equivalent, or kept |
| K (keep) | A route that stays server-rendered | Nothing: the test moved |

Every row was classified and linked before the file was deleted. The K rows moved to `test_public_routes.py` and `test_db_devices_and_curated_grants_migrations.py`; the pure R rows with no API twin moved to `test_service_helpers.py` and `test_health_views.py`. The suite went from 3,563 collected tests to 2,815.

## Conventions

- **Files.** One file per module or area: `test_<module>.py`, `test_controller_<module>.py`, `test_api_<area>.py`, `test_db_<column>_migration.py`. A regression in an existing module goes in that module's file.
- **Config and protocol regressions are text checks.** Squid ACL or protocol semantics go in `tests/test_squid_conf_regressions.py`; the sni-router's HAProxy config and relay in `tests/test_haproxy_conf_regressions.py`; the dashboard HTTPS front in `tests/test_dashboard_tls_front.py`. A logic test of a helper can't see Squid's `at_step` or FORMAT behavior; these can.
- **Shape of a file.** A module docstring naming the code path and the issue, then `from __future__ import annotations`, then bare imports (`import db`, `import matching`, `from services import report`), never `from common import ...`.
- **Names.** Plain `def test_<sentence>()` functions that state the behavior, for example `test_path_bearing_call_is_not_suppressed_by_a_prior_path_less_entry`. The docstring or a comment names the GH issue ("internal #64") or the review item (S2.1, S2.6 in the review history) the test guards.
- **No test classes.** Classes in test files are fakes (`FakeResponse`, `_FakeSocket`, `_FakeTechnitium`, `FakeIPRoute`).
- **Helpers.** Small per-file factory functions (`_insert_*`, `_add_device`, `_exec`) for direct SQL; `tests/api_factories.py` for API tests.
- **API contract tests.** Assert the whole object for an area's main read (exact keys catch leaks and silent contract changes). For a write, assert the status, `notice.code` and the DB state. For a validation branch, assert `error.code` and `error.field`. Each area file has a needs-a-session (401) test and a needs-CSRF (403) test.
- **Background loops.** `run_loop`/`start()` get the same trio: calls repeatedly, stops promptly, reports errors through `on_error` without dying. Wait with `wait_until`, never a fixed sleep.
- **Time.** Inject `now=`, `sleep=` or `clock=`. Never monkeypatch `time.sleep`/`time.monotonic` behind a function whose defaults captured them at import.
- **Guard the guard.** A test that scans for things (codes, routes) has a companion proving the scan finds something, so it can't pass vacuously (`test_the_scan_finds_the_codes_it_is_meant_to_find`, `test_the_guard_covers_the_endpoints_that_exist_today`).
- **SPA tests.** Test file next to the component. Query by role and accessible name, never CSS class (that also tests accessibility). Capture the request body in the MSW handler when it matters, and assert the notice shown afterwards.
- **e2e data.** Unique per project (`testInfo.project.name` in names, MACs, domains). Restore any global setting a spec changes. Never use a subscription URL or anything else that needs the internet.

## Mutation-testing verification approach

How a fix is shown to be caught by its test. Use it for every nontrivial regression test:

1. Confirm the target test passes with the fix in place.
2. Reintroduce the bug with a precise, minimal string replace in the source: flip the comparison, remove the one line that was the fix.
3. Re-run the test (or its file) and confirm it fails for the expected reason. Read the assertion message; don't just check the exit code.
4. Restore the fix by applying the same string replace in reverse. **Never use `git checkout`, `git checkout -- <file>` or `git stash` to revert.** They reset the whole file or tree to the last commit and silently discard unrelated uncommitted work.
5. Re-run and confirm the test passes again, which proves the restore was exact.

A test that still passes in step 3 is not exercising the code path it claims to.

## Adding a test

**Python.** Pick the file (see [Conventions](#conventions)) and start from a neighbouring test. Use `conn` for module logic. Use `signed_in` with `tests/api_factories.py` for the API. Fake the network at the module's seam. Run the file alone (`pytest tests/test_<x>.py -v`), then the whole suite. On Windows, check `pytest -rs` for your test: if it skips there, CI is its first real run.

**Go.** Put `_test.go` in the same package. Satisfy interfaces with recording fakes (`fakeSender`, `fakeHandler`), use `knftables.NewFake` for nftables, and use a script on `PATH` for an exec'd binary. Run `gofmt -l .`, `go vet ./...`, `go test ./...`, and `-count=10` for anything timing-related.

**Vitest.** Name it `<Component>.test.tsx` next to the component and import `describe`/`it`/`expect` from `vitest`. Render with `renderPage`/`renderWithRouter` (`renderWatch` for the Watch app) and register `server.use(http.get(...))` for every endpoint the component calls. Drive it with `userEvent` and assert both what was sent and what is shown. Keep the folder's coverage above its threshold.

**Playwright.** Name it `spa/e2e/<area>.spec.ts`. Create data through `apiPost` with names unique per project, open the menu when `isMobile`, and call `expectNoA11yViolations` on each page. Rows only the proxy or discovery would write go in a new `seed_<name>()` in `dashboard/e2e_server.py`, with the name added to `E2E_SEED` in `spa/playwright.config.ts`.

## Tests that change with code

| Change | Fails until | Test |
|---|---|---|
| New top-level `dashboard/*.py` imported by `dashboard.py`, `services/` or `webapi/` | it is on `dashboard/Dockerfile`'s COPY line | `test_dashboard_dockerfile.py::test_every_local_dashboard_module_that_is_imported_is_copied_into_the_image`, `test_host_tuning_status.py::test_dashboard_dockerfile_copies_every_dashboard_module_the_app_imports` |
| New message code in `services/` or `webapi/` (`ServiceError`, `Notice`, `not_found`, `ApiError`), or a `ResolverSettingsError` or `ProtectionSettingsError` in `common/dns_resolver.py` or `common/dns_protections.py` | it has English in `spa/src/i18n/locales/en/server.json`, using only params the code sends | `test_i18n_server_codes.py` |
| New `access_log` reason or unapprovable reason | it is in `report.json` `reasons` / `unapprovable` | `test_i18n_server_codes.py::test_every_report_reason_has_an_english_label` |
| New table in `common/db.py` | it is in `_ALL_TABLES` or `EXCLUDED_TABLES` | `test_backup.py::test_every_table_is_backed_up_or_deliberately_excluded` |
| New settings key | it is in `SETTINGS_ALLOWLIST` or `EXCLUDED_SETTINGS` | `test_backup.py::test_every_setting_is_backed_up_or_deliberately_excluded` |
| New parameterless GET that needs a query string | it has a `SAMPLE_QUERY` entry | `test_api_no_secrets.py::test_no_parameterless_get_endpoint_returns_a_secret` |
| Old classic address added to or dropped from the redirects | `CLASSIC_PAGE_RULES` and `_ROUTES` in `services/ui_links.py` agree with the test table | `test_classic_redirects.py::test_the_table_above_covers_every_redirect_rule`, `test_ui_links.py::test_every_redirect_rule_has_a_target` |
| Dashboard-side diagnostic message reworded or added | `diagnosticPatterns.json` and `health.json` match it | `test_diagnostic_patterns.py`; `src/i18n/translateDiagnostic.test.ts` |
| FORMAT line in `squid.conf.template` or a helper's `field_count` | both agree (macros plus `%DATA`) | `test_squid_conf_regressions.py` field-count tests |
| `dns_nameservers` in `proxy/squid.conf.template` / `LOOKUPS` in `common/destination_check.py` | Squid and the destination check ask the same resolver, Technitium's box listener | `test_destination_check.py::test_squid_asks_what_the_check_asks` |
| `BOX_RESOLVER` in `common/dns_layout.py` | `destination_check.BOX_RESOLVER`, `DesiredTechnitiumSettings.dns_endpoints()` and the first-start `dnsServerLocalEndPoints` in `technitium/entrypoint.sh` use it | `test_destination_check.py::test_technitiums_mode_is_its_box_listener_only`, `test_controller_technitium_sync.py::test_dns_endpoints_include_the_box_resolver`, `test_technitium_service.py::test_entrypoint_applies_the_settings_no_environment_variable_covers` |
| Relay mark or table in `sni-router/entrypoint.sh` | `sni_router_sync.RELAY_REPLY_MARK`/`RELAY_REPLY_TABLE` match | `test_haproxy_conf_regressions.py::test_relay_mark_and_table_match_the_controller_health_check` |
| Compose variable | it is in `.env.example` (and written by `setup.sh` when it has no default) | `test_setup_script.py` |
| systemd unit, sysusers file or script a unit runs | `setup.sh` installs and enables it | `test_setup_script.py` |
| nftables redirect port or a new LAN listener | `setup.sh`'s firewall ports cover it | `test_setup_script.py::test_firewall_ports_cover_every_port_devices_are_sent_to` |
| Conntrack sysctl drop-in or NIC tuning values | the poller expects the same values | `test_host_tuning_status.py::test_the_poller_expects_what_the_boot_configuration_sets` |
| `technitium/Dockerfile` `FROM` or `dns-plugin/tools/fetch-technitium-refs.sh` `VERSION` | the same Technitium version; the fetch script's checksum and commits present, and no Docker | `test_technitium_pins.py` |
| `dashboard/Dockerfile` SPA stage or `.dockerignore` | the digest pin, lockfile install, order and ignores hold | `test_dashboard_dockerfile.py` |
| A service that mounts `optigate_config`, or its `USER` or capabilities | it runs as `proxy`, or as root with `CAP_CHOWN` | `test_db_sidecar_ownership.py` |
| The runbook's interception kill-switch command | `docs/server/g1-runbook.md` still contains it (compared with whitespace collapsed) | `test_diagnostic_poller.py::test_runbook_kill_switch_names_only_the_interception_services` |

## Gotchas

- **The suite needs Python 3.12 to collect.** `tests/test_api_allowlist.py` uses a backslash inside an f-string expression (PEP 701), a `SyntaxError` before 3.12. CI pins 3.12.
- **CI can't catch 3.12-only code on the proxy side.** The proxy image runs `common/*.py` and the helpers on Debian bookworm's Python 3.11. Run `python3.11 -m compileall -q common proxy` when touching them; no test guards it.
- **`block_network` guards only the openers it lists.** Raw sockets (DNS in `destination_check`, mDNS, nudges) are not blocked, so an un-faked call really goes out. A module with a new opener must be added to the fixture.
- **Don't combine `conn` with `api_app`/`dashboard_app`.** Each repoints `db.DB_PATH`, and the fixture set up last wins. In app tests, use `db.get_conn()`, `db_conn` or the factories.
- **Touching the DB without a fixture writes to a shared file.** It lands in `<tmp>/optigate_pytest_default.db`, which outlives the run and leaks state between tests.
- **Only `dashboard.py` is reloaded per test.** Module-level state elsewhere (captive-portal limiters, the Crunchyroll resolver, `destination_check`'s memory) needs a reset fixture, or tests interfere when run together.
- **Default-argument clocks can't be monkeypatched.** `wait_for_worker(sleep=time.sleep, now=time.monotonic)` captured the real functions at import, so patching `readiness.time` silently does nothing. Pass them explicitly (`tests/test_controller_readiness.py` docstring).
- **A fixed sleep in a thread test flakes under a loaded full run.** Use `wait_until`, which returns as soon as the condition holds.
- **A test written on Windows may never have run.** AF_UNIX, POSIX-mode and SIGALRM tests skip there and first execute in CI. Check `pytest -rs`.
- **A test reads the runbook.** `test_diagnostic_poller.py::test_runbook_kill_switch_names_only_the_interception_services` opens `docs/server/g1-runbook.md` and asserts the kill-switch command, with whitespace collapsed so rewrapping is safe. Moving the file or changing the command breaks the suite.
- **The settings-key scan skips `dashboard/services/` and `dashboard/webapi/`.** `_setting_keys_used_in_code()` in `test_backup.py` reads only top-level files of `common/`, `dashboard/`, `controller/`, `proxy/`, `defaults/`. A key used only in those packages must be added to backup's lists by hand.
- **The server-code scan reads only `services/` and `webapi/`.** A code raised elsewhere is unchecked: `watch_page.py`'s `watch.bad_request` has no `server.json` entry and shows the server's English text.
- **A parameterless GET that needs a query fails `test_api_no_secrets.py`.** Every discovered `/api/v1` GET must answer 200; add the endpoint to `SAMPLE_QUERY`.
- **Go tests don't build on Windows or macOS.** Linux-only files define types and functions the `nft` and `ipc` packages and the arp-worker command need. Use CI, WSL or a VM.
- **CRLF checkouts fail the format checks locally.** `.gitattributes` pins LF only for `*.sh`, `*.py`, `*.service`, `*.template`, Dockerfiles, compose and `.env.example`. With `core.autocrlf=true`, `.go`, `.ts` and `.tsx` files are CRLF in the working tree, so `gofmt -l .` and Prettier's default `endOfLine: "lf"` report them. CI's checkout is LF.
- **`sh -n` catches syntax only.** CI parses `#!/bin/sh` scripts with dash since internal #463, but a bash-only command that is valid syntax (`[[ ... ]]`, `local` outside a function) still passes; only running the script finds it.
- **Both e2e projects share one database.** Desktop and phone run against one server. Name data per project, restore global settings (`shell.spec.ts` resets the interface default; `settings.spec.ts` blanks the network range), and keep `workers: 1`.
- **The e2e server is never reused.** Playwright stops with "already used" if anything answers on its port: a server left running would serve its own build and an old database (seeds that are consumed once, such as the outdated device, would be gone). Stop it, or run on another port with `E2E_PORT`.
- **`yarn e2e` runs `python`.** The web server command needs a real `python` on `PATH` with `dashboard/requirements.txt` installed. In Git Bash on Windows, `python` can be the Microsoft Store stub.
- **MSW fails every unhandled request.** A component that calls a new endpoint needs a handler (`server.use`) in each test that renders it; the error names the request.
- **Run pytest from the repo root.** `pytest.ini` there sets `testpaths = tests`; tests find source files relative to `tests/`, but rootdir-dependent options come from that file.
