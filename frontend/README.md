# Decision Making Tool — Frontend

Spanish version: [README_ES.md](README_ES.md).

The Decision Making Tool is a spatial conservation prioritization platform for Colombia. People compare conservation solutions on a map. This repository is the Angular web app.

Dashboard numbers for **known** areas (national, departments, municipalities, and so on) are **precomputed** and read straight from public Vercel Blob (public object storage). When someone **draws a custom polygon**, the app asks the Metrics API (backend repository) to calculate those metrics live.

## Directory structure

| Folder | Purpose |
| --- | --- |
| `src/` | Application code |
| `public/` | Static assets served by Angular |
| `public/data/layer-manifest/` | Development-only copy of the published Blob layer manifest (ignored by Git) |
| `scripts/manifest/` | Downloads and checks that local preview copy |
| `scripts/config/` | Writes the production environment file from build-time variables |
| `feature-tests/` | Feature Behavior Tests, test runner, and test catalog (own `package.json`) |
| `docs/` | Product design docs, mockup notes, and team feedback |
| `firestore.rules`, `firebase.json` | Firestore security rules and their emulator config |
| `.husky/` | Git pre-commit hook (lint-staged) |

## Architecture

The app is an Angular single-page app (SPA — the whole UI runs as one page that swaps content in and out, no full reloads). It has three moving parts:

- **App shell** (`app.html`, `app-shell.ts`) — a resizable three-column layout: left sidebar, center map, right sidebar. One root component (`App`) assembles it and owns modals (welcome screen, Solution Finder).
- **Feature areas**, each its own folder under `src/app/features/`:
  - `solution-finder/` — the guided questionnaire that matches user answers to one of ~170 pre-built conservation scenarios.
  - `left-sidebar/` — toggles for reference layers (ecosystems, species, costs, boundaries).
  - `map/` — the ArcGIS map itself: rendering solution rasters, drawing custom AOIs (Areas of Interest), admin boundary clicks.
  - `analysis/` — the right sidebar's Overview / AOI / Comparison tabs and their metrics.
  - `auth/` — Firebase login, tier gating, SIRAP (Sistema Regional de Áreas Protegidas) access requests.
- **Shared state** — one injectable service, `AppStateService` (`core/services/app-state.service.ts`), holds cross-cutting state (active solution, selected AOI, right-sidebar mode) using Angular signals (a reactive value container, similar to an Observable but simpler to read). Every panel reads from and writes to this one service instead of talking to each other directly — that's what keeps three independent UI panels in sync.

**Data flow mirrors the precomputed-vs-live split:** known-AOI numbers and layer definitions come from versioned JSON manifests on Vercel Blob; solution rasters are ArcGIS `ImageryTileLayer`s built from COG (Cloud Optimized GeoTIFF) files; custom-polygon metrics go through the Metrics API.

Stack: Angular (standalone components, no legacy NgModules), Tailwind CSS, ArcGIS Maps SDK for JavaScript, ngx-translate for English/Spanish i18n, Firebase Auth.

## Run locally

The project uses Yarn 4 via Corepack. If you only have npm installed, run `corepack enable` first.

```bash
yarn install
yarn start
```

Open `http://localhost:4200/`. Firebase Auth is tied to `localhost`; `127.0.0.1` will fail login.

`yarn start` downloads the published layer manifest into `public/data/layer-manifest/` when the development environment uses the local copy, then runs `ng serve`. Custom polygons go through `proxy.conf.json` to the **remote** Metrics API (`https://api.decision-making-support-tool.xyz`), so you can draw areas without running the backend. To hit a local backend instead, point that proxy (or `metricsApiBaseUrl`) at it.

## Configuration

Copy `.env.example` → `.env.production.local` for local builds; in CI, set the same names as build variables. Every value is optional; empty values keep the committed production Firebase config and catalog defaults.

**Which catalog the app shows** is one setting: `CATALOG_RELEASE_INDEX_BLOB_URL`, the address of a Runtime Catalog Release Index (`catalog-release-index.json`). Empty uses the default release in `shared/runtime-manifest.constants.mjs`, for production builds and `yarn start` alike. To preview another catalog with `yarn start`, set `catalogReleaseIndexBlobUrl` in `src/environments/environment.ts` without committing it. The backend repository publishes the catalogs and explains how they fit together ("What 'the catalog' is" in its README).

**Where files load from:** every file the catalog lists loads from the address the selected release gives it; the app does not rewrite addresses. The few public files the app addresses itself (department, municipality and SIRAP boundaries, identify layers, the species and ecosystem lookup tables, user guides) load from `PUBLIC_FILE_HOST_URL`, which defaults to the public GCS bucket. Regional files load through signed links, over the `/private-files/` rewrite unless `PRIVATE_FILE_PROXY_PATH` is set to empty.

### Rolling back a catalog release

1. Find the address the site runs now: `curl <site>/version.json` (`catalogReleaseIndexUrl`; written by `yarn build:test`), or the build's `CATALOG_RELEASE_INDEX_BLOB_URL` and, if unset, the default in `shared/runtime-manifest.constants.mjs`.
2. Choose the previous release index. Published releases live at `https://storage.googleapis.com/pnn-priorizando-la-naturaleza-public/catalog-releases/<release>/catalog-release-index.json`. Check it answers: `curl -I <address>`.
3. Set the release, then redeploy:
   - **Vercel:** set the build variable `CATALOG_RELEASE_INDEX_BLOB_URL` for that environment and redeploy. Removing the variable returns to the default.
   - **GTIC test site:** `yarn build:test` pins the address in `package.json`; change it there and redeploy.
4. Verify in the browser's network panel that the site requests that `catalog-release-index.json`, open a scenario, and, with a regional account, open a regional scenario.
5. The signing service only signs files listed in its Signable File Registry. If the previous release has regional files at other object paths, rebuild the registry from both releases first (backend `metrics-api-vm-runbook.md`, "Build the Signable File Registry").

A release loads files from the hosts it lists. A release published before the GCS migration (for example `3.7.1` or `3.8.0`) lists Vercel Blob addresses, so rolling back to it loads those files from Vercel Blob, and needs the Vercel copies to still exist.

**Known exception:** if a catalog release introduces a layer ID the left sidebar hasn't seen before, also update `LAYER_ID_SYNONYM_GROUPS` in `src/app/features/left-sidebar/map-layers-panel/map-layers-panel.utils.ts`. That alias table is hardcoded, not manifest-driven.

## Tests

```bash
yarn lint
yarn test                    # unit tests (Vitest)
yarn test:manifest-preview   # local preview manifest scripts
yarn test:firestore-rules    # needs Java for the Firestore emulator
```

Feature Behavior Tests live in `feature-tests/`, with their own dependencies:

```bash
cd feature-tests
npm ci
npm run test:view-test-catalog   # browse every test and its latest result
npm run test:gate                # full release gate
```

A few download tests start a local Metrics API. They expect the backend checkout next to this folder at `../backend` (set `DMT_TEST_BACKEND_DIR` otherwise) and read its service-account keys from that checkout's `secrets/` folder.

## Build

```bash
yarn build:vercel
```

This writes the production environment file from build-time variables, then runs `ng build` into `dist/eco-plan/browser/`. `METRICS_API_BASE_URL` points custom-polygon requests at the Metrics API's full origin (for example `https://test-priorizandolanaturaleza-api.parquesnacionales.gov.co`). The backend must list this app's origin in its `DMT_CORS_ORIGINS`. If `METRICS_API_BASE_URL` is omitted, production uses the same-origin `/metrics-api` path, which only Vercel rewrites (`vercel.json`).

## Deployment

The frontend is a static site, not a container. Any CI/CD pipeline needs only:

1. `yarn install --immutable` (Node.js 22, Yarn 4 through Corepack; `yarn.lock` is committed)
2. `yarn build:vercel` with the build variables from `.env.example` set in the environment
3. Serve `dist/eco-plan/browser/` as static files, answering every unknown path with `index.html` (the app does client-side routing)

Vercel does this automatically on push (`vercel.json`, `.vercelignore`).

## Git hooks

Run `yarn prepare` once after cloning to install the pre-commit hook, which runs lint-staged on changed files.
