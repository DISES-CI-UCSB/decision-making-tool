# Feature tests

Release tests for the decision-making tool: the test catalog, the runner, and live API and browser tests. Every command and option is described in `package.json` (the `//` keys) and at the top of `scripts/test-runner.ts`.

## Choosing a test target

A test target is a named deployment the tests point at: its site, its Metrics API, its buckets, the Firebase project it signs in with, and the hosts its pages may contact. Targets live in [`test-targets.json`](test-targets.json), which you can read without knowing the code.

Pick one with `DMT_TEST_TARGET` or `--target`. With neither, the tests use `vercel-staging`.

```bash
DMT_TEST_TARGET=gtic-test npm run test:feature -- F-220
npm run test:single -- FBT-002 --target gtic-test
```

Each run prints the target, site, and API on its first lines. An unknown name stops the run and lists the valid names.

| Target | What it means |
|---|---|
| `vercel-staging` | The default. The Vercel staging site and the Metrics API on the VM, the values the tests used before targets existed. |
| `gtic-test` | The GTIC (Colombian national parks IT) test site and its Metrics API. Data must come only from GTIC hosts and its two buckets. Vercel and the VM are forbidden. The site still signs in with the DISES Firebase project, because the GTIC Firebase project does not exist yet (UCS-233). |
| `local` | This checkout's app on the runner's local page server, with the VM Metrics API unless `DMT_TEST_SERVICE_URL` names another one. |

Every `DMT_TEST_*` variable still wins over the target's value, so you can point one run at a preview deployment (`DMT_TEST_APP_URL`) or a local API (`DMT_TEST_SERVICE_URL`). Key files are named by path only, for example `DMT_TEST_FIREBASE_ADMIN_KEY_FILE`; never paste key contents into `test-targets.json`.

To point the tests' own Firebase clients at another project, for example a rehearsal project, set `DMT_TEST_FIREBASE_PROJECT_ID`, `DMT_TEST_FIREBASE_AUTH_DOMAIN`, `DMT_TEST_FIREBASE_API_KEY`, and `DMT_TEST_FIREBASE_ADMIN_KEY_FILE` together. They change only where the tests create throwaway users and their records. The site under test keeps the Firebase project it was built with.

Each target's `networkAllowlist` is what Migration Tests (provisional name) check a page visit against. Every request is sorted into target data, approved third party, forbidden, or unknown by `tests/support/network/target-host-allowlist.ts`. A new map, font, or sign-in host shows up as unknown until someone adds it to the allowlist on purpose.
