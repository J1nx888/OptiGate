# Frontend overview

The `spa/` project: the admin single-page app served at `/app/` and the kid-facing Watch app served at `/watch`, both TypeScript + React built by one Vite config. Read this before touching anything under `spa/`; it covers the toolchain, how the builds are served, routing, the data layer, auth, state, i18n, dates, theming and tests.

**Source:** `spa/package.json`, `spa/vite.config.ts`, `spa/vitest.config.ts`, `spa/playwright.config.ts`, `spa/tsconfig*.json`, `spa/eslint.config.js`, `spa/.yarnrc.yml`, `spa/.npmrc`, `spa/.nvmrc`, `spa/.prettierrc.json`, `spa/index.html`, `spa/watch.html`, `spa/src/`, `spa/e2e/`; hosting in `dashboard/spa_host.py`, `dashboard/watch_page.py`, `dashboard/Dockerfile` (stage `spa-build`), `dashboard/services/ui_links.py`; launchers `dashboard/dev_server.py`, `dashboard/e2e_server.py`
**Related:** [pages.md](pages.md), [components.md](components.md), [watch-app.md](watch-app.md), [kids-app.md](kids-app.md), [../dashboard/overview.md](../dashboard/overview.md), [../dashboard/api.md](../dashboard/api.md), [../testing/overview.md](../testing/overview.md)

## At a glance

- Three apps, one project: the admin SPA (`spa/index.html` → `spa/src/main.tsx`, served at `/app/`), the Watch app (`spa/watch.html` → `spa/src/watch/main.tsx`, served at `/watch`) and the Kids Dashboard (`spa/kids.html` → `spa/src/kids/main.tsx`, served at `/kids`, [kids-app.md](kids-app.md)). They share the toolchain, the theme, the i18n setup and a few modules (`ApiError`, the `Notice` type, `looseT`); the Watch app has its own HTTP client, query client and components.
- The admin SPA is the only admin interface. It replaced the classic server-rendered pages area by area; they were removed before 2.0, and their old addresses redirect to the same pages here (`/` opens `/app/report`; [../dashboard/routes.md](../dashboard/routes.md#old-classic-addresses)).
- The admin SPA talks only to the same-origin JSON API at `/api/v1` (session cookie `og_session` + `X-CSRF-Token` on writes). The Watch app talks only to `/watch/api/v1` and has no admin session.
- `yarn build` writes `spa/dist/`; the dashboard image builds it in a Node 24 stage and copies only `dist/` to `/app/spa_dist`. No Node.js in the runtime image.
- `dashboard/spa_host.py` serves `/app/*`: `index.html` never cached, `/app/assets/*` cached for a year (content-hashed names), a strict CSP, and a plain 503 when the build is missing.
- Stack: React 19, TypeScript 6.0, MUI 9, TanStack Query 5, Zustand 5, React Router 8, React Hook Form 7, i18next 26, Luxon 3, Axios 1.
- Toolchain: Node 24, Yarn 4.18 via Corepack, a 7-day package release-age gate, dependency install scripts disabled.
- Gates: `yarn verify` (lint, format, types, unit tests with coverage thresholds, build) and `yarn e2e` (Playwright + axe against the real Flask app on `127.0.0.1:8799`).
- Every visible string goes through i18next (English only); API messages carry a stable `code` the SPA translates. Dates are UTC on the wire and shown in the household time zone from `GET /api/v1/meta`.

## Where to change things

| Task | Start here | Also update |
|---|---|---|
| Add or upgrade a dependency | `yarn add` / `yarn up` inside `spa/` (the age gate applies) | `spa/yarn.lock` (committed); `tests/test_dashboard_dockerfile.py` keeps passing |
| Change the Node version | `spa/.nvmrc`, `engines` in `spa/package.json`, the digest-pinned `FROM node:24-…` in `dashboard/Dockerfile` | `tests/test_dashboard_dockerfile.py::test_the_node_build_image_is_pinned_by_digest`; CI reads `spa/.nvmrc` |
| Proxy another Flask path in development | `server.proxy` in `spa/vite.config.ts` | this doc |
| Change the admin SPA's CSP or caching | `SPA_CSP` / `register()` in `dashboard/spa_host.py` | `tests/test_api_foundation.py`, [../security/overview.md](../security/overview.md) |
| Change the Watch page's CSP or headers | `WATCH_CSP` / `_harden()` in `dashboard/watch_page.py` | `tests/test_watch_api.py`, [watch-app.md](watch-app.md) |
| Add a page | the recipe in [components.md](components.md#adding-a-new-page) | [pages.md](pages.md) |
| Change the side navigation | `NAV_ITEMS` / `NavKey` in `spa/src/navigation.ts` (an integration folder's entry comes from its `admin.ts`, [integration folders](../architecture/integration-folders.md)) | `spa/src/i18n/locales/en/nav.json`, `spa/src/components/shell/SideNav.test.tsx`, [pages.md](pages.md) |
| Change where an old classic address leads | `dashboard/services/ui_links.py` | `tests/test_classic_redirects.py`, `tests/test_ui_links.py` |
| Change request defaults (timeouts, CSRF header, 401 handling) | `spa/src/api/client.ts` | `spa/src/auth/authStore.test.ts`, `spa/src/hooks/hooks.test.tsx` |
| Change caching/retry defaults | `spa/src/api/queryClient.ts` | per-query overrides in `spa/src/api/endpoints/*.ts` |
| Change sign-in / sign-out | `spa/src/auth/*`, the `onSignOut` handler in `TopBar` (`spa/src/components/shell/TopBar.tsx`) | `spa/src/auth/*.test.ts(x)`, `spa/e2e/shell.spec.ts`, [../security/overview.md](../security/overview.md) |
| Add an i18n namespace | `spa/src/i18n/index.ts` (`resources`) + `spa/src/i18n/locales/en/<ns>.json`; also `spa/src/i18n/kidsPages.ts` if the Kids Dashboard or Watch page uses it (a Kids or Watch test fails otherwise) | typed automatically through `spa/src/i18n/i18next.d.ts`; an integration folder's `text.json` is its own untyped namespace (`useIntegrationText()`) |
| Add a server message code | the Python service or route that raises it | `spa/src/i18n/locales/en/server.json`; `tests/test_i18n_server_codes.py` |
| Add a diagnostic message shape (Health, Events) | `spa/src/i18n/diagnosticPatterns.json` + `diagnostics.<id>` in `health.json` | `tests/test_diagnostic_patterns.py`, `EXAMPLES` in `spa/src/i18n/translateDiagnostic.test.ts` |
| Change colors, radius, typography, motion | `spa/src/theme/theme.ts` | `spa/e2e/shell.spec.ts` (dark background, no transitions under reduced motion), axe contrast in every spec |
| Change lint rules or the literal-string exclusions | `spa/eslint.config.js` | — |
| Change coverage thresholds | `coverage.thresholds` in `spa/vitest.config.ts` | [../testing/overview.md](../testing/overview.md) |
| Seed e2e data the API can't create | a `seed_*()` function in `dashboard/e2e_server.py`, listed in `_ON_REQUEST_SEEDS` | `seed()` in `spa/e2e/helpers.ts`; [testing: keeping the e2e suite reliable](../testing/overview.md#keeping-the-e2e-suite-reliable) |

## History: the classic interface

The SPA replaced the classic Flask/Jinja admin pages area by area, with both interfaces running side by side and sharing one sign-in. The classic one was then removed before 2.0: its code, its HTTP Basic sign-in, the `ui_default` switch, and the SPA's migration plumbing (`migration.ts`, `NotYetMigratedPage`, each nav item's `legacyPath`). `AppLink` is now a plain router link styled as an MUI link. The internal planning notes record the replacement for every classic test that was deleted (the internal planning notes, the internal planning notes, the internal planning notes, the internal planning notes).

## Technology stack

Ranges from `spa/package.json`; the resolved version in `spa/yarn.lock` is the same unless noted.

| Concern | Package | Version |
|---|---|---|
| UI runtime | `react`, `react-dom` | ^19.3.0 |
| Language | `typescript` | ~6.0.0 (locked 6.0.3) |
| Build / dev server | `vite`, `@vitejs/plugin-react` | ^8.3.0, ^6.1.1 |
| Components | `@mui/material`, `@mui/system` (+ `@emotion/react` ^11.14.0, `@emotion/styled` ^11.14.1) | ^9.4.0 |
| Charts | `@mui/x-charts` | ^9.14.0 |
| Icons | `@fortawesome/fontawesome-svg-core`, `@fortawesome/free-solid-svg-icons` (^7.3.1), `@fortawesome/react-fontawesome` (^3.5.0) | — |
| Routing | `react-router` | ^8.4.0 |
| Server state | `@tanstack/react-query` | ^5.103.2 |
| Long lists | `@tanstack/react-virtual` (window virtualizer: `DataTable`'s `virtual` mode, the Watch app's `VirtualVideoGrid`) | ^3.14.13 |
| Client state | `zustand` | ^5.0.15 |
| HTTP | `axios` | ^1.20.0 |
| Forms | `react-hook-form` | ^7.88.0 |
| i18n | `i18next`, `react-i18next` | ^26.4.2, ^17.0.15 |
| Dates | `luxon` (+ `@types/luxon` ^3.7.5) | ^3.7.2 |
| Unit tests | `vitest`, `@vitest/coverage-v8`, `jsdom` | ^5.0.1, ^5.0.1, ^30.1.1 |
| Component tests | `@testing-library/react` ^16.3.3, `@testing-library/dom` ^10.4.2, `@testing-library/user-event` ^14.6.7, `@testing-library/jest-dom` ^7.0.1 | — |
| API mocking | `msw` | ^2 (locked 2.15.0) |
| End-to-end | `@playwright/test` ^1.63.0, `playwright-core` 1.63.0, `@axe-core/playwright` ^4.13.0 | — |
| Lint | `eslint` ^9 (locked 9.39.5), `@eslint/js` ^9, `typescript-eslint` ^8.70.1, `eslint-plugin-react-hooks` ^7.1.1, `eslint-plugin-react-refresh` ^0.5.7, `eslint-plugin-jsx-a11y` ^6.10.2, `eslint-plugin-i18next` ^6.1.5, `eslint-config-prettier` ^10.1.8, `globals` ^17.12.0 | — |
| Format | `prettier` | ^3.9.8 |

Two pins are deliberate: TypeScript stays on 6.0 because typescript-eslint's peer range ends below 6.1, and ESLint stays on 9 because `eslint-plugin-jsx-a11y` does not declare ESLint 10.

## Toolchain and package policy

| File | Setting | Purpose |
|---|---|---|
| `spa/.nvmrc` | `24` | Node 24 LTS for nvm and CI (`actions/setup-node` reads it) |
| `spa/package.json` | `"engines": { "node": ">=24.0.0 <25" }` | Refuses other Node majors (`engine-strict` in `.npmrc`) |
| `spa/package.json` | `"packageManager": "yarn@4.18.0+sha512…"` | Corepack runs exactly this Yarn, hash-checked |
| `spa/.yarnrc.yml` | `npmMinimalAgeGate: "7d"` | Refuses any package version published less than 7 days ago |
| `spa/.yarnrc.yml` | `enableScripts: false` | Dependencies cannot run install/postinstall scripts (allow one individually through `dependenciesMeta`) |
| `spa/.yarnrc.yml` | `enableTelemetry: false`, `nodeLinker: node-modules` | No telemetry; plain `node_modules` (no PnP) |
| `spa/.npmrc` | `min-release-age=7`, `ignore-scripts=true`, `engine-strict=true` | The same three rules for anything run with npm |
| `spa/.prettierrc.json` | `singleQuote`, `printWidth: 100`, `trailingComma: "all"` | Formatting; `.prettierignore` skips `*.md`, `steps`, build outputs and `.yarnrc.yml` |

Bypass the age gate for one command only, after reviewing the release: `yarn up <pkg> --no-time-gate`. Never change the gate globally.

First-time setup on a dev machine:

```bash
npm install -g corepack
corepack enable yarn
cd spa
yarn install
```

### Scripts

| Script | Command | Use |
|---|---|---|
| `dev` | `vite` | Dev server on `127.0.0.1:5173` (strict port), proxying Flask paths |
| `build` | `tsc -b && vite build` | Type-checks all three TS projects, then bundles both entries into `dist/` |
| `preview` | `vite preview` | Serves the built `dist/` on `127.0.0.1:4173` |
| `typecheck` | `tsc -b` | Types only (`tsconfig.app.json`, `tsconfig.node.json`, `tsconfig.e2e.json`) |
| `lint` | `eslint --max-warnings=0 .` | Any warning fails |
| `lint:fix` | `eslint --fix .` | — |
| `format` | `prettier --write .` | — |
| `format:check` | `prettier --check .` | — |
| `test` | `vitest run` | Unit/component tests once |
| `test:watch` | `vitest` | Watch mode |
| `coverage` | `vitest run --coverage` | Tests plus the per-folder coverage thresholds |
| `e2e` | `playwright test` | Builds, starts `dashboard/e2e_server.py`, runs desktop + phone with axe |
| `verify` | `yarn lint && yarn format:check && yarn typecheck && yarn coverage && yarn build` | The gate; stops at the first failure |

CI (`.github/workflows/tests.yml`) runs the same steps: job `spa` (install `--immutable`, lint, format check, typecheck, coverage, build) and job `e2e` (runs alongside `spa`, building the SPA itself; installs `dashboard/requirements.txt` and Chromium, runs `yarn e2e`, uploads `spa/playwright-report` on failure).

## Directory layout

| Path | Contents |
|---|---|
| `spa/index.html` | Admin SPA document; `#root`, favicon/manifest from Flask's `/static/`, script `/src/main.tsx` |
| `spa/watch.html` | Watch app document; `<meta name="referrer" content="origin">`, script `/src/watch/main.tsx` |
| `spa/e2e/` | Playwright specs (`*.spec.ts`), `global.setup.ts` (signs in once), `helpers.ts` (axe check, API seeding) |
| `spa/design/brand/` | Source brand graphics (not bundled; `src/assets/optigate-mark.webp` is cut from them) |
| the internal planning notes | Classic-test replacement audit |
| `spa/src/main.tsx`, `App.tsx` | Admin entry: i18n + auth hooks, providers, `RouterProvider`, `Notifier`, `ConfirmDialog` |
| `spa/src/router.tsx` | Every admin route, lazy page chunks, `RouteHandle` |
| `spa/src/navigation.ts` | `NavKey` union and `NAV_ITEMS` (the menu) |
| `spa/src/api/` | `client.ts` (Axios, `pageClient`), `requests.ts` (`post`, `put`, `del`), `errors.ts` (`ApiError`), `queryClient.ts`, `types.ts` (`Notice`, `Paginated`, `AccessSelection`), `endpoints/<area>.ts` |
| `spa/src/auth/` | `authStore.ts`, `RequireAuth.tsx`, `LoginPage.tsx`, `safeNext.ts` |
| `spa/src/components/` | Shared UI ([components.md](components.md)); `shell/` (app frame), `form/` (`RhfTextField`, `RhfCheckbox`) |
| `spa/src/hooks/` | `useActionMutation`, `useConfirm`, `useListParams`, `useServerFieldErrors` |
| `spa/src/stores/` | Zustand stores `uiStore`, `noticeStore`, `confirmStore`; `safeStorage` |
| `spa/src/i18n/` | `index.ts`, `i18next.d.ts`, `locales/en/*.json`, `serverMessage` + `useServerText`, `looseT`, `translateDiagnostic` + `diagnosticPatterns.json`, `formatNumber` |
| `spa/src/datetime/` | `format.ts`, `locale.ts`, `useHouseholdZone.ts` |
| `spa/src/schedules/` | `windowLabel.ts` (day/window/gap labels) |
| `spa/src/pages/` | One folder per area ([pages.md](pages.md)) plus `NotFoundPage`, `RouteErrorPage` |
| `spa/src/theme/` | `theme.ts` (light/dark MUI theme) |
| `spa/src/watch/` | The Watch app ([watch-app.md](watch-app.md)) |
| `spa/src/kids/` | The Kids Dashboard ([kids-app.md](kids-app.md)) |
| `spa/src/test/` | `setup.ts`, `renderWithProviders.tsx`, `renderWatch.tsx`, `msw/handlers.ts`, `msw/server.ts` |
| `spa/src/assets/` | `optigate-mark.webp` (used by `BrandMark`) |

Imports use the `@/` alias for `spa/src` (`resolve.alias` in `vite.config.ts`, `paths` in `tsconfig.app.json`).

## Build entries and base paths

`spa/vite.config.ts` sets `base: '/app/'` and two Rolldown inputs:

| Input | HTML | Dev URL | Production URL | Served by |
|---|---|---|---|---|
| `main` | `spa/index.html` | `http://127.0.0.1:5173/app/` | `/app/` and every `/app/<path>` | `dashboard/spa_host.py` |
| `watch` | `spa/watch.html` | `http://127.0.0.1:5173/app/watch.html` | `/watch` | `dashboard/watch_page.py` |
| `kids` | `spa/kids.html` | `http://127.0.0.1:5173/app/kids.html` | `/kids` | `dashboard/kids_page.py` |

Because `base` is `/app/`, both documents load their hashed JS/CSS from `/app/assets/…`; the Watch page's assets are therefore served by `spa_host.py` too. Each entry only gets the chunks it imports. Build output: `outDir: 'dist'`, `emptyOutDir: true`, `sourcemap: false`. The React Router `basename` is `/app`, so route paths in code are router-relative (`/users/3`, not `/app/users/3`).

## Development workflow

Two terminals. Terminal 1, from the repository root, runs the real dashboard on `http://127.0.0.1:8787` with a throwaway database:

```bash
python dashboard/dev_server.py
```

Terminal 2 runs Vite with hot reload:

```bash
cd spa
yarn dev
```

Open `http://127.0.0.1:5173/app/` and sign in with the dev credentials `dashboard/dev_server.py` sets (`admin` / `devpassword123`; dev-only values). `dev_server.py` puts `common/` on `sys.path`, points `OG_DB_PATH`, `OG_CA_CERT_PATH` and `OG_DASHBOARD_TLS_PATH` at a temp directory (`optigate_dashboard_dev`), clears `LOCAL_NETWORK`, and runs `dashboard.main()` (plain HTTP on `DASHBOARD_PORT=8787`).

Vite proxies these prefixes to `OG_FLASK_DEV_URL` (default `http://127.0.0.1:8787`), all with `changeOrigin: false`:

| Prefix | Why |
|---|---|
| `/api` | The admin JSON API |
| `/static` | Favicon, icons and the web app manifest referenced by `index.html` |
| `/ca-cert` | The CA certificate download linked from Users and Settings |
| `/watch/api` | The Watch app's API |
| `/watch/yt` | OptiGate's copies of YouTube's IFrame API scripts |

`changeOrigin: false` keeps the browser's `Host` header, so the dashboard's cross-origin write check (`dashboard._reject_cross_origin_writes`, which compares `Origin` with `Host`) passes.

## How the dashboard serves the builds

| Concern | Admin SPA (`spa_host.py`) | Watch app (`watch_page.py`) |
|---|---|---|
| Routes | `GET /app/` and `GET /app/<path:subpath>` (Flask redirects `/app` → `/app/`) | `GET /watch` |
| Document | `dist/index.html` for every non-asset path (client-side routing) | `dist/watch.html` |
| Assets | `/app/assets/<file>` via `send_from_directory` (safe join; a missing file is a 404, never `index.html`) | Same `/app/assets/` files |
| Caching | Document `no-store` (the global `_no_store_html` makes it `no-store, must-revalidate`); assets `public, max-age=31536000, immutable` | Document `no-store` |
| CSP | `SPA_CSP`: `default-src 'self'`; `script-src 'self'`; `style-src 'self' 'unsafe-inline'` (Emotion injects styles); `img-src 'self' data:`; `font-src 'self' data:`; `connect-src 'self'`; `manifest-src 'self'`; `worker-src 'self'`; `object-src 'none'`; `base-uri 'none'`; `form-action 'self'`; `frame-ancestors 'none'` | `WATCH_CSP`: the same directives without `manifest-src` and `worker-src` (both fall back to `default-src 'self'`), with `img-src` extended to `https://i.ytimg.com https://yt3.ggpht.com`, plus `frame-src https://www.youtube-nocookie.com` |
| Other headers | `X-Content-Type-Options: nosniff`, `Referrer-Policy: same-origin`; `X-Frame-Options: DENY` globally | `Referrer-Policy: origin`, `nosniff` |
| Build missing | 503 text "The new OptiGate interface isn't included in this build…" | 503 text |
| Build location | `spa_dist_dir()`: `OG_SPA_DIST` (Flask config or env) else `dashboard/spa_dist` (`/app/spa_dist` in the image) | Same |
| Auth | None for the shell; data needs a session | None; viewer identified by source IP ([../dashboard/watch-backend.md](../dashboard/watch-backend.md)) |

The image build (`dashboard/Dockerfile`, stage `spa-build`): `node:24-bookworm-slim` pinned by digest, `CI=1`, `corepack enable`; copies `spa/package.json`, `spa/yarn.lock`, `spa/.yarnrc.yml`, `spa/.npmrc` first and runs `yarn install --immutable` (the age gate and script block travel into the build); then copies `spa/` and runs `yarn build`. The Python runtime stage does `COPY --from=spa-build /spa/dist /app/spa_dist`. The root `.dockerignore` keeps the host's `spa/node_modules`, `spa/dist` and test outputs out of the context. Full build and deploy steps: [../server/deployment.md](../server/deployment.md).

## Routing

`spa/src/router.tsx` builds one `createBrowserRouter` with `basename: '/app'`:

```text
/login                       LoginPage (public)
<RequireAuth>                errorElement: RouteErrorPage
  <AppShell>                 TopBar + SideNav + BottomBar + <Outlet/>
    index                    → Navigate /home
    page(...) routes         lazy-loaded page components
    redirects                /integrations, the addresses from before Rules and System
    *                        NotFoundPage
```

- `page(path, titleKey, loader, exportName)` returns a `RouteObject` whose `lazy()` imports the module and picks the named export, so each page module becomes its own chunk and the first load fetches only the shell. A missing export throws (`Page module has no export named …`).
- `handle.titleKey` is a `NavKey`, so the compiler checks that every page title exists in `nav.json`. `TopBar` reads the deepest match's handle for the bar title and `document.title` (`"<title> · OptiGate"`).
- `OLD_SYSTEM_ADDRESSES` (`spa/src/pages/system/oldAddresses.tsx`) sends the old Health, Settings and Events addresses to their place on `/system`.
- The full route table with components, endpoints and tests is in [pages.md](pages.md#route-map).

`spa/src/navigation.ts` defines the menu: `NavKey` (every page's key and title key), `NavPage` (`key`, `to`, optional `icon`, `badge: 'home' | 'health' | 'youtube' | 'requests'`, `integration`), `NavGroup` (`group`, `icon`, `startsOpen`, `children`), `NAV_ITEMS` (Home, Children, Devices, Rules, Integrations, Activity, System), `NAV_PAGES` (every page in one list, the tabs of Devices, Rules and System and every setting included, for Home's search) and `BOTTOM_BAR` (the phone's bar). Page addresses are older than the menu: Children is `/users`, Activity holds `/report` and `/alerts`, and `/health`, `/settings` and `/events` lead to System. Integrations lists the built-in pages, then each integration folder's (`ADMIN_FOLDERS`), keyed `integration:<key>` (`FolderNavKey`) and labelled by the folder's `nav` text ([integration folders](../architecture/integration-folders.md)).

## Data layer

### API client

`spa/src/api/client.ts` exports the one Axios instance `api`:

| Setting | Value |
|---|---|
| `baseURL` | `/api/v1` |
| `timeout` | `DEFAULT_TIMEOUT_MS` = 30 s; calls that wait on an outside source pass `LONG_TIMEOUT_MS` = 180 s (category create/sync, Crunchyroll and show approvals, admin save, uploads, catalog refresh, YouTube key/approve/block/decide) |
| Headers | `Accept: application/json` |
| Request interceptor | Adds `X-CSRF-Token` (from the auth hooks) to every non-`GET`/`HEAD`/`OPTIONS` request, and sends `{}` when a `POST`/`PUT`/`PATCH` has no body: the server takes a change only as JSON or an upload (`dashboard/webapi/guards.py`) |
| Response interceptor | Turns every failure into an `ApiError`; a 401 from anything but `/auth/login` calls `onUnauthorized()` |
| `configureAuth(hooks)` | Called once by `authStore.ts` to supply `getCsrfToken` and `onUnauthorized` |

`POST`, `PUT` and `PATCH` always send a JSON body (an empty `{}` when there is nothing to send): the API's guard (`dashboard/webapi/guards.py`) refuses a write that isn't JSON or multipart, and only a bodyless `DELETE` is exempt. File uploads pass `FormData` and let Axios set the multipart boundary.

`spa/src/api/requests.ts` has the endpoint files' `post(url, body?, timeout?)`, `put(url, body)` and `del(url)`: each returns the answer's body, a `NoticeResponse` unless the call names another type. Use them in a new endpoint file rather than a local copy.

`pageClient(baseURL, marker)`, also in `client.ts`, is the client of a page with no admin session: the Kids Dashboard's `kidsApi` and the Watch app's `watchApi`. It uses `DEFAULT_TIMEOUT_MS`, sends `marker` (`X-OptiGate-Kids`, `X-OptiGate-Watch`) on every request and turns every failure into an `ApiError`; no CSRF token, no 401 handling.

### Errors

`spa/src/api/errors.ts`: every error body is `{ "error": { "code", "text", "params"?, "field"? } }`. `ApiError` (extends `Error`) carries `status`, `code` (a key in the `server` namespace), `params`, `field` and the English `text` as `message`. `ApiError.from(error)` maps:

| Case | `status` | `code` |
|---|---|---|
| Body matches the error shape | HTTP status | the body's code |
| No response (network down, timeout) | 0 | `network.unreachable` |
| Any other HTTP failure | HTTP status | `http.unexpected` |
| A non-Axios error | 0 | `client.unexpected` |

### Query defaults

`spa/src/api/queryClient.ts`:

| Option | Value | Why |
|---|---|---|
| `staleTime` | 10 s | Live allow/block state should look fresh |
| `refetchOnWindowFocus` | `true` | Coming back to the tab refreshes |
| `retry` | never for a 4xx `ApiError`; up to 2 retries otherwise | A client error won't fix itself |
| `mutations.retry` | `false` | Writes are never repeated |

Per-query overrides: `useSessionQuery` (`retry: false`, `staleTime: Infinity`), `useMetaQuery` (30 s poll, only while signed in), `useEventsQuery` (60 s), `useHealthQuery` (15 s), `useReportQuery` (30 s), `useTimeZones` (`staleTime: Infinity`); paged lists use `placeholderData: keepPreviousData`.

### Endpoint modules and query keys

Each `spa/src/api/endpoints/<area>.ts` holds the area's TypeScript types (snake_case, as on the wire), a key factory, `use…Query` hooks, and a plain object of mutation functions that resolve to `NoticeResponse` (`{ notice }`). Keys start with the area prefix, so invalidating `<area>Keys.all` refreshes every query of that area.

| Module | Keys | Query hooks / fetchers | Mutation functions |
|---|---|---|---|
| `allowlist.ts` | `allowlistKeys`: `all`, `groupNames()`, `entry(id)`, `group(id)` | `useAllowlistGroupNamesQuery`, `useAllowlistEntryQuery`, `useAllowlistGroupQuery` | `allowlistApi` |
| `auth.ts` | `authKeys.session` | `useSessionQuery`, `fetchSession` | `login`, `logout`, `useLoginMutation`, `useLogoutMutation` |
| `categories.ts` | `categoryKeys`: `all`, `list()`, `lookup(domain)`, `detail(id)`, `domains(id, params)` | `useCategoriesQuery`, `useCategoryLookupQuery`, `useCategoryQuery`, `useCategoryDomainsQuery` | `categoriesApi` |
| `devices.ts` | `deviceKeys`: `all`, `list(params)`, `detail(id)`, `group(id)` | `useDevicesQuery`, `useDeviceQuery`, `useGroupQuery` | `devicesApi`, `groupsApi` |
| `domains.ts` | `domainKeys`: `all`, `list(params)`, `detail(id)` | `useDomainsQuery`, `useDomainQuery` | `domainsApi` |
| `events.ts` | `eventKeys.list` | `useEventsQuery` | — |
| `health.ts` | `healthKeys.view` | `useHealthQuery` | `setDnsPinningMode`, `resetNicBaseline` |
| `integrations.ts` | `integrationKeys.crunchyroll` | `useCrunchyrollQuery` | `crunchyrollApi` |
| `lookups.ts` | `lookupKeys`: `entities`, `timeZones`, `origin(from)` | `useEntityLookups`, `useTimeZones`, `useOrigin` | — |
| `meta.ts` | `metaKeys.all` | `useMetaQuery` | — |
| `overrides.ts` | — | — | `overridesApi` (`create`, `cancel`) |
| `report.ts` | `reportKeys`: `all`, `view(params)` | `useReportQuery` | `reportApi` (`approve`, `dismiss`) |
| `schedules.ts` | `scheduleKeys`: `all`, `list()`, `detail(id)` | `useSchedulesQuery`, `useScheduleQuery` | `schedulesApi` |
| `siteCheck.ts` | `siteCheckKeys.all` | `useSiteCheck` (asks again for each press, never kept) | — |
| `settings.ts` | `settingsKeys`: `all`, `view`, `rewrite` | `useSettingsQuery`, `useRewriteStatusQuery` | `settingsApi` |
| `users.ts` | `userKeys`: `all`, `list()`, `detail(id)`, `sites(target, who, page, perPage)` | `useChildrenQuery`, `useUserDetailQuery`, `useTargetSitesQuery` | `usersApi` |
| `youtube.ts` | `youtubeKeys`: `view` (`['integrations','youtube']`), `usage` (`[…,'usage']`) | `useYouTubeQuery`, `useYouTubeUsageQuery` | `youtubeApi` |

Shared shapes: `spa/src/api/types.ts` (`Notice` with `level` and optional `followup`, `NoticeResponse`, `PageInfo`, `Paginated<T>`, `AccessSelection`); `users.ts` also exports types other modules reuse (`PatternJson`, `AssignedDomain`, `ScheduleSummary`, `ScheduleWindow`, `DayCode`, `CoverageGap`, `Show`); `DomainMode` lives in `components/badges.tsx`. Every function's HTTP method and path is listed per page in [pages.md](pages.md); endpoint semantics are in [../dashboard/api.md](../dashboard/api.md).

Mutations run through `useActionMutation` ([components.md](components.md#hooks)): toast the server's notice, map field errors, then invalidate the listed keys plus `metaKeys.all` (the nav badges) whether the call succeeded or not. Each area keeps its invalidation list in `pages/<area>/shared.tsx` (`DOMAIN_INVALIDATE`, `CATEGORY_INVALIDATE`, `SCHEDULE_INVALIDATE`, `DEVICE_INVALIDATE`, `SETTINGS_INVALIDATE`) or next to the page (`REPORT_INVALIDATE` in `pages/report/useApprove.ts`).

## Authentication flow

```text
main.tsx imports auth/authStore      → configureAuth(): CSRF getter + 401 handler
RequireAuth (layout route)           → useSessionQuery: GET /auth/session (once per load)
   200 → setSession(): status 'signed_in', username, csrfToken (memory only)
   error → markSignedOut() → <Navigate to="/login?next=<path+query>">
LoginPage                            → POST /auth/login {username, password}
   ok → setSession, seed authKeys.session, navigate(safeNext(next))
any API 401 (not /auth/login)        → markSignedOut → RequireAuth redirects to /login
TopBar "Sign out"                    → POST /auth/logout, then queryClient.clear(),
                                       markSignedOut, navigate('/login') even if the call failed
```

| Piece | File | Notes |
|---|---|---|
| `useAuthStore` | `spa/src/auth/authStore.ts` | `status: 'unknown' \| 'signed_in' \| 'signed_out'`, `username`, `csrfToken`, `setSession`, `markSignedOut`; never persisted |
| `RequireAuth` | `spa/src/auth/RequireAuth.tsx` | Spinner while `unknown`; `next` is the current path + query |
| `LoginPage` | `spa/src/auth/LoginPage.tsx` | React Hook Form (`register` + MUI `inputRef`), both fields required; shows the translated server error; title "Sign in to OptiGate"; a signed-in visitor is sent straight to `next` |
| `safeNext(raw)` | `spa/src/auth/safeNext.ts` | Only `/…` paths; `//host`, `/\host` and absolute URLs fall back to `/report` |

The session cookie `og_session` is HttpOnly and `SameSite=Strict` (checked in `spa/e2e/shell.spec.ts`). Server-side session rules (idle and absolute expiry, rate limiting, revocation) are in [../security/overview.md](../security/overview.md). `Notifier` and `ConfirmDialog` sit outside the router in `App.tsx`, so a notice pushed just before a redirect to `/login` still shows there.

## Client state

Zustand holds client state only; server data lives in TanStack Query and is never copied into a store.

| Store | File | State | Persisted |
|---|---|---|---|
| `useAuthStore` | `spa/src/auth/authStore.ts` | session status, username, CSRF token | No |
| `useUiStore` | `spa/src/stores/uiStore.ts` | `sidebarCollapsed`, `openNavGroups`, `tableSorts` (per `tableId`), `openSections` (per `RememberedAccordion` id) | Yes: `localStorage` key `og_ui` (version 1) through `safeJSONStorage` |
| `useNoticeStore` | `spa/src/stores/noticeStore.ts` | toast queue; `pushNotice()` for use outside React | No |
| `useConfirmStore` | `spa/src/stores/confirmStore.ts` | the one open confirm request and its promise | No |

`spa/src/stores/safeStorage.ts` wraps `localStorage` in try/catch, so a private window or disabled storage only loses the preference. The light/dark choice is not in `uiStore`: MUI's `useColorScheme` keeps it in its own `localStorage` entry. Details per store: [components.md](components.md#stores).

## Internationalization

- Each page loads only its namespaces: the admin app every one (`spa/src/i18n/index.ts`), the Kids Dashboard and the Watch page `common`, `kids`, `watch` and `server` (`spa/src/i18n/kidsPages.ts`). `src/test/setup.ts` gives a test in `src/kids/` or `src/watch/`, or one that renders with `renderWatch`, the kids' set, and fails any test that translates from one of the app's namespaces its page didn't load.
- `spa/src/i18n/init.ts` initialises i18next synchronously (`initAsync: false`) with bundled English resources: `lng: 'en'`, `fallbackLng: 'en'`, `supportedLngs: ['en']`, `defaultNS: 'common'`, `interpolation.escapeValue: false` (React escapes; never feed `t()` output to `dangerouslySetInnerHTML`). It also sets Luxon's default locale and `document.documentElement.lang` on language change.
- `spa/src/i18n/i18next.d.ts` declares `CustomTypeOptions` from `resources.en`, so `t('ns:key')` keys are compile-checked. Keys built from data use `looseT()` or a local `LooseT` cast.
- Text about phones that have the app (`pages/devices/`) is in `away.json`; the other integrations' is in `integrations.json`. What to call things: [wording.md](wording.md).
- Plurals use i18next suffixes (`_one`, `_other`) with a `count` option. Inline markup is written as tags in the JSON (`<strong>`, `<code>`, `<a>`) and mapped to React elements with `<Trans components={…}>`, never as raw HTML.

| Namespace | File | Used by |
|---|---|---|
| `common` (default) | `locales/en/common.json` | Shared components (actions, status, pagination, access selector, global sites, not found, route error, tables, pickers, the DNS pinning card, time ranges) |
| `nav` | `nav.json` | Nav labels, page and setting titles, back links, health/YouTube alerts |
| `auth` | `auth.json` | Login page, sign out |
| `server` | `server.json` | Every API message `code` (`useServerText`, `useWatchServerText`) |
| `report`, `users`, `domains`, `categories`, `schedules`, `devices`, `integrations`, `health`, `events`, `settings` | `<ns>.json` | The matching page area ([pages.md](pages.md)) |
| `watch` | `watch.json` | The Watch app |

Server messages: the API sends `code`, English `text` and `params`. `useServerText()` translates `code` in the `server` namespace, falls back to the trimmed English text, formats any `*_at` param holding a UTC timestamp in the household zone, and appends a `followup` sentence. Every code the Python side can raise must have an entry in `server.json` (`tests/test_i18n_server_codes.py`).

Diagnostic text written by other processes (device warnings, IPv6 findings, host tuning effects, sni-router problems, Events messages built from them) is matched against `spa/src/i18n/diagnosticPatterns.json` (50 entries of `{id, source, pattern}` with named groups) and rendered through `health.json` `diagnostics.<id>` by `translateDiagnostic()`; unknown text is shown unchanged.

Lint enforces the rule: `i18next/no-literal-string` in `jsx-only` mode errors on literal JSX text and attribute values in `src/**/*.tsx` (tests and `src/test/` excepted). Attributes that never carry UI text are excluded in `spa/eslint.config.js` (styling, routing, form, ARIA-id plumbing, `tableId`, `scope`, `data-*`).

## Dates and numbers

- The API sends ISO-8601 UTC strings. `useHouseholdZone()` returns `household_time_zone` from `GET /api/v1/meta` (`'UTC'` until it loads); timestamps are shown in that zone, with the zone abbreviation in the text ("10/02/2026, 4:00 PM EDT") or in the column header (Activity).
- Formatting follows the browser's own variant of the UI language: `formattingLocale()` in `spa/src/datetime/locale.ts` picks the first `navigator.languages` entry with the UI language's base (en-US gives `10/02/2026` and `6:00 PM`, en-GB `02/10/2026` and `18:00`), and `i18n/init.ts` sets it as Luxon's `Settings.defaultLocale`.
- Helpers live in `spa/src/datetime/format.ts` (`formatTimestamp`, `splitTimestamp`, `formatClock`, `formatTimeIn`, `zoneAbbreviation`, `elapsedSeconds`) and the `Timestamp` component; numbers use `formatNumber()` (`Intl.NumberFormat` in the UI language). Reference: [components.md](components.md#date-time-and-number-utilities).

## Theming

`spa/src/theme/theme.ts` exports one MUI `theme` used by both apps:

- `cssVariables: { colorSchemeSelector: 'data' }` with `colorSchemes.light` and `colorSchemes.dark`, so the scheme can be forced per browser through a data attribute while "system" still follows the device.
- Palette tokens come from the retired classic interface's stylesheet, except the light primary: `#2563eb` instead of the classic `#2f6fed`, which fails WCAG AA (4.17:1) on the `#f3f5fa` page background. Dark background `#0f172a`, paper `#1a2438`.
- `shape.borderRadius: 12`; system-ui font stack; buttons without uppercase; defaults `MuiButton.disableElevation`, `MuiCard` `outlined`, `MuiTextField` `small`.
- `MuiCssBaseline.styleOverrides` drops every transition under `prefers-reduced-motion: reduce`: sections, menus, dialogs and toasts appear without sliding or fading. Spinners still turn (they are animations, not transitions). The e2e suite runs with reduced motion and depends on this.
- `App.tsx` renders `<CssBaseline enableColorScheme />`. System > Settings > Look (`LookSetting`) switches `system` / `light` / `dark` with `useColorScheme().setMode`, per browser.

## Accessibility

- `eslint-plugin-jsx-a11y` (recommended) lints every `src/**/*.tsx`.
- Every e2e spec calls `expectNoA11yViolations()` (`spa/e2e/helpers.ts`): axe with the `wcag2a`, `wcag2aa`, `wcag21a`, `wcag21aa` tags must report nothing, on desktop Chrome and a Pixel 7 profile; `spa/e2e/shell.spec.ts` also checks dark mode.
- Conventions the code follows: one `h1` per page, `h2` per card (`SectionCard`); icon-only buttons have `aria-label`; table checkboxes are labelled; collapsibles set `aria-expanded`/`aria-controls`; decorative images use `alt=""`; nav links render as links (not `role="button"`); tables scroll inside their card on narrow screens.
- Specific fixes worth keeping: `FileField` keeps the hidden `<input type="file">` outside its button (axe `nested-interactive`); the SideNav's bottom controls are a `div` list, not a `ul` (axe `list`); the Watch app paints on `background.paper` so secondary text meets contrast.

## Testing summary

| Layer | Tool | Where | Run |
|---|---|---|---|
| Unit / component | Vitest 5 (jsdom, URL `http://localhost/app/`), Testing Library, user-event, MSW 2 | `spa/src/**/*.test.ts(x)` (46 files) | `yarn test`, `yarn coverage` |
| End-to-end | Playwright + axe, projects `setup` → `desktop` (Desktop Chrome) and `phone` (Pixel 7) | `spa/e2e/*.spec.ts` (13 specs) | `yarn e2e` |
| Cross-checks in pytest | `tests/test_ui_links.py`, `tests/test_classic_redirects.py`, `tests/test_i18n_server_codes.py`, `tests/test_diagnostic_patterns.py`, `tests/test_dashboard_dockerfile.py`, `tests/test_api_foundation.py`, `tests/test_watch_api.py` | `tests/` | `pytest` (repo root) |

Vitest and Playwright tests are cited in these docs as `file` › "test name".

- `spa/vitest.config.ts` merges the Vite config; `setupFiles: ['./src/test/setup.ts']`, `restoreMocks: true`, `testTimeout: 15_000`. Coverage (v8) covers `src/**/*.{ts,tsx}` minus tests, `src/test/**`, both `main.tsx` files and `.d.ts`, with thresholds of 70 % lines / 60 % branches on `src/components/**`, `src/hooks/**`, `src/datetime/**`, `src/auth/**` and `src/watch/**`. Pages are held to "every behavior tested" rather than a number.
- `src/test/setup.ts` starts the MSW server with `onUnhandledRequest: 'error'` and resets the four Zustand stores and `localStorage` after each test.
- `spa/playwright.config.ts`: `baseURL` `http://127.0.0.1:8799/app/`, one worker, not fully parallel (one shared database), one retry on CI; the `webServer` runs `yarn build && python ../dashboard/e2e_server.py` with `E2E_PORT` (8799 unless set) and `E2E_SEED=watch`, never reusing a running server. Every context asks for reduced motion (`contextOptions.reducedMotion`), which the theme honours, so nothing is moving when a spec acts on it. `global.setup.ts` signs in once and saves `e2e/.auth/admin.json` (gitignored).
- `dashboard/e2e_server.py` serves the real app with a throwaway database and `OG_SPA_DIST=spa/dist`, without `dashboard.main()`'s background threads, so an e2e run never reaches the network. The first run needs `yarn playwright install chromium` and a `python` with `dashboard/requirements.txt` installed.

Test utilities are described in [components.md](components.md#test-utilities); the whole test strategy, CI and fixtures are in [../testing/overview.md](../testing/overview.md).

## Gotchas

- **Keep `changeOrigin: false` in the Vite proxy.** With `true`, Flask sees `Host: 127.0.0.1:8787` while the browser sends `Origin: http://127.0.0.1:5173`, and `_reject_cross_origin_writes` answers every write with 403.
- **The CSRF token lives only in memory.** Persisting it would let any script with storage access forge writes; a reload gets it again from `GET /auth/session` using the HttpOnly cookie. Guard: `spa/src/auth/authStore.test.ts` › "adds the CSRF token to writes but not to reads".
- **The admin SPA's CSP allows images only from `'self'` and `data:`, and no inline or third-party scripts.** Remote images (YouTube thumbnails) and CDN scripts silently fail in admin pages; only the Watch page's CSP allows the YouTube image and player hosts. Guard: `tests/test_api_foundation.py::test_client_side_routes_get_index_html_uncached_with_the_spa_csp`.
- **`index.html` must stay uncached and assets immutable.** A deploy is picked up on the next navigation; a tab still running the old build fails to load renamed chunks, so `RouteErrorPage` reloads the tab by itself, once for each build (`spa/src/pageFiles.ts`), and offers "Reload" if that didn't help. Guard: `tests/test_api_foundation.py::test_hashed_assets_are_cached_for_a_year`, `::test_missing_asset_is_404_not_index_html`.
- **Every visible string goes through `t()`.** A literal in JSX fails `yarn lint` (`i18next/no-literal-string`), and a server code without a `server.json` entry fails pytest. Guard: `tests/test_i18n_server_codes.py::test_every_server_message_code_has_an_english_translation`, `::test_server_translations_only_use_params_the_code_sends`.
- **The 7-day age gate and `enableScripts: false` are supply-chain controls, not inconveniences.** Bypass the gate for one reviewed command only (`--no-time-gate`); allow a build script per package through `dependenciesMeta`. Guard: `tests/test_dashboard_dockerfile.py::test_the_age_gate_and_script_block_travel_into_the_build`, `::test_the_spa_is_installed_from_the_lockfile_only`.
- **TypeScript stays on `~6.0` and ESLint on `^9`.** typescript-eslint's peer range ends below TypeScript 6.1 and `eslint-plugin-jsx-a11y` does not declare ESLint 10; upgrading either breaks `yarn lint`.
- **The light primary color is `#2563eb` on purpose.** The classic `#2f6fed` fails WCAG AA contrast on the page background, and axe fails every e2e spec. Guard: `expectNoA11yViolations()` in `spa/e2e/*.spec.ts`.
- **Zustand stores are module singletons.** A new store must be reset in `spa/src/test/setup.ts`, or state leaks between tests.
- **A built SPA must exist for the admin interface to load.** There is no classic fallback any more: without `spa/dist` (or an image built without the Node stage), `/app/` answers a plain-text 503, while `/` and the old classic addresses still redirect there. Guard: `tests/test_api_foundation.py::test_app_answers_503_when_the_spa_is_not_built`.
