[← Back to E3-FO-35 documentation set](./README.md)

# Firebase project setup guide for GTIC

> **Status: derived from the scripts in `frontend/scripts/firebase-setup/`.** Spatial Lab rehearsed steps 0 to 4, 6 to 11, and 14 on a fresh throwaway project, and every Firebase-backed release test passed against it. Step 5's Google provider, step 12 (Google Support), and step 13 (needs a person) were not rehearsed end to end. This guide replaces the older "Firebase project transfer checklist": GTIC builds its own project instead of taking over Spatial Lab's.

This page is self-contained. Other pages link here instead of repeating it.

## 1. Overview

GTIC (Grupo de Tecnologías de Información y Comunicaciones, the Parques Nacionales IT team) builds its own Firebase project. Firebase is Google's app platform, and a project is one sealed bundle of settings, users, and data. GTIC's project copies the settings of Spatial Lab's project, `dises-decision-making-tool`:

- **Google sign-in** only, plus an authenticator-app second step (TOTP, a time-based one-time password: the 6-digit code from an authenticator app).
- **Firestore** (Firebase's document database) with this repository's security rules.
- **A service account** (a robot identity) for the Metrics API.
- **An email link target** that only Google Support can set.

Nothing carries over from Spatial Lab's project, and no accounts are imported. Everyone signs in again and sets up their authenticator again. Saved scenarios stay in Spatial Lab's project. GTIC owns the new project from the start.

GTIC sends Spatial Lab back two things: the **project ID** and the **public web config** (seven values; see [step 8](#step-8-register-the-web-app-script)). These are not secrets. GTIC never sends keys, key files, tokens, or signed links, in tickets, chat, or email.

## 2. Before you start

**Roles.** The person running setup needs:

- **Owner** on the new project. Owner is the top role in IAM (Identity and Access Management, Google Cloud's access control). It covers every permission the scripts use.
- **Billing Account User** (`roles/billing.user`) on the billing account, to link it in step 2.
- Permission to create a service-account key. If GTIC's organization blocks keys (policy `iam.disableServiceAccountKeyCreation` or `iam.managed.disableServiceAccountKeyCreation`), GTIC needs an exception for the service accounts in steps 11 and 14. Step 0 reports this.

**Billing.** Billing must be on, on the Blaze (pay-as-you-go) plan. The Identity Platform upgrade, which the authenticator step needs, only runs from the API on a project with billing. The free tier covers 50,000 monthly active users.

**Tools.**

- Node 22 or newer.
- `gcloud` (Google Cloud's command-line tool), signed in as an Owner: `gcloud auth login`.
- A checkout of the `frontend` folder. The setup scripts use only Node's built-in modules, so they need no `yarn install`. The two `yarn` shortcuts in this guide (`yarn firebase-setup:verify` and `yarn test:firestore-rules`) need Yarn; the plain `node` commands shown beside them do not.

**Who does what.**

| Task | GTIC | Spatial Lab |
| --- | --- | --- |
| Create project, billing, Owners, Firestore location | Yes, all GTIC's own choices | Nothing needed |
| Console steps 1 and 5 | Yes | Advises |
| Run the setup scripts | Yes | Writes them |
| Google Support case | Yes (needs project Owner) | Supplies the text |
| Service-account key, mounted on the API | Yes (GTIC's server operator mounts keys) | Never sees it |
| Set test build variables, publish `test` branch | Runs the pipeline | Sets values |
| First super-admin | Signs in; Owner runs step 13 | Advises |
| Release tests | Provides the test-only admin key to the tester | Runs them |

## 3. Step-by-step setup

Each step says where it happens: **Console** (the Firebase or Google Cloud website), **Script**, or **Google Support**. Every script lives in `frontend/scripts/firebase-setup/`. Run each from `frontend/` as `node scripts/firebase-setup/<script> --project <id> ...`; the short names below omit that prefix. Each one:

- needs `--project <id>`; nothing defaults to a project,
- checks first and changes nothing when the setting is already right, so it is safe to run again,
- accepts `--dry-run` to only report, and `--help` for its options,
- never prints keys or tokens.

In the commands below, `<id>` is GTIC's project ID.

### Step 0. Check prerequisites (Script, read-only)

```bash
node scripts/firebase-setup/00-check-prerequisites.mjs --project <id>
```

Create the project first (step 1). The script reads the project's permissions, so it cannot run before the project exists.

**Check:** the first line reads "✓ Step 0. Prerequisites". The billing line says "not enabled yet" until step 2.

### Step 1. Create the project (Console)

GTIC chooses the Google Cloud project, the project name and ID, where it sits in GTIC's organization, and who the Owners are. Spatial Lab does not need to know any of these. The ID cannot change later.

If GTIC created the project in Google Cloud rather than the Firebase Console, add Firebase to it:

```bash
node scripts/firebase-setup/01-add-firebase.mjs --project <id>
```

**Check:** the script reports "Firebase is added".

### Step 2. Attach billing (Console or Script)

Link a GTIC billing account. `gcloud billing accounts list` shows the IDs; use one whose OPEN column is True, because a closed account links without error but leaves billing off.

```bash
node scripts/firebase-setup/02-link-billing.mjs --project <id> --billing-account <ACCOUNT_ID>
```

**Check:** "Billing is enabled".

### Step 3. Turn on APIs (Script)

```bash
node scripts/firebase-setup/03-enable-apis.mjs --project <id>
```

It turns on Cloud Resource Manager, Firebase Management, Firebase Hosting, Firebase Rules, Cloud Firestore, IAM, Identity Toolkit, Security Token, and Service Usage. It never turns anything off.

**Check:** "All 9 required APIs are enabled".

### Step 4. Upgrade Authentication to Identity Platform (Script)

```bash
node scripts/firebase-setup/04-upgrade-identity-platform.mjs --project <id>
```

Without billing this fails with `HTTP 400 BILLING_NOT_ENABLED`. Until this step passes, Authentication does not exist, so steps 5, 6, 7, 12, and 13 stop with "step 4 not done".

**Check:** "Authentication subtype is IDENTITY_PLATFORM".

### Step 5. Turn on Google sign-in (Console, then Script)

In the Firebase Console: Authentication, Sign-in method, Add new provider, Google, Enable. Pick a support email, then Save. This must be the Console because it creates the OAuth web client (the Google sign-in identity for the app) for you.

**If the project sits in a Google Workspace organization, check the OAuth consent screen's user type in Google Cloud (Google Auth Platform, Audience). It must be External.** Internal lets only GTIC-domain accounts sign in.

Then set the Email/Password provider: `on` on a **test** project, `off` on production.

```bash
node scripts/firebase-setup/05-google-sign-in.mjs --project <id> --password-sign-in on
```

Spatial Lab's release tests sign throwaway users in with a password, so a test project needs it on. With it off, a password sign-in fails with `auth/operation-not-allowed`. The Firestore rules refuse a first user record from any method but Google either way.

**Check:** "Google provider is enabled" and the Email/Password state you asked for.

### Step 6. Turn on TOTP with 5 adjacent intervals (Script)

```bash
node scripts/firebase-setup/06-enable-totp.mjs --project <id>
```

An adjacent interval is a neighbouring 30-second code window the server also accepts. The script sets the whole second-factor list to TOTP only, so SMS codes stay off.

**Check:** "TOTP enabled, adjacent intervals 5" and "SMS second factor off".

### Step 7. Set authorized domains (Script)

```bash
node scripts/firebase-setup/07-authorized-domains.mjs --project <id> \
  --domain test-priorizandolanaturaleza.parquesnacionales.gov.co --domain localhost
```

The app signs in with a popup (`signInWithPopup`), so every host that opens the popup must be listed. The script also adds the project's own `<site>.firebaseapp.com` and `<site>.web.app`, which serve the sign-in helper pages. Those two exist only after step 8 creates the default Hosting site, so **run this step again after step 8**.

Projects made after 28 Apr 2025 no longer list `localhost` by default; leave it off production. Add the production host later the same way. The script only adds; it never removes a domain.

GTIC's test site sends no `Cross-Origin-Opener-Policy` header today (checked 1 Dec 2026), so popups work. If GTIC's gateway ever adds one, it must be `same-origin-allow-popups`.

**Check:** no "Missing" line.

### Step 8. Register the web app (Script)

```bash
node scripts/firebase-setup/08-register-web-app.mjs --project <id>
```

Since 15 Oct 2026, Firebase creates a project's default Hosting site only on demand. Its `firebaseapp.com` host becomes the web app's `authDomain`, so the script makes sure that site exists first, then registers one web app named `dises-web-app`.

It writes the seven build values to `frontend/.env.firebase-web-config.local` (gitignored): `FIREBASE_API_KEY`, `FIREBASE_AUTH_DOMAIN`, `FIREBASE_PROJECT_ID`, `FIREBASE_STORAGE_BUCKET`, `FIREBASE_MESSAGING_SENDER_ID`, `FIREBASE_APP_ID`, and `FIREBASE_MEASUREMENT_ID`. `FIREBASE_STORAGE_BUCKET` and `FIREBASE_MEASUREMENT_ID` may be empty: the app uses neither Cloud Storage for Firebase nor Analytics. `GOOGLE_CLIENT_ID` stays empty. Send that file's values to Spatial Lab.

Now run step 7 again so the new site's two hosts are authorized.

**Check:** the five required values are filled.

### Step 9. Create Firestore (Script)

```bash
node scripts/firebase-setup/09-create-firestore.mjs --project <id> --location <location>
```

Native mode, with delete protection on. GTIC chooses the location, for example `southamerica-east1`. It cannot change after creation.

**Check:** "(default) database: FIRESTORE_NATIVE".

### Step 10. Deploy the security rules (Script)

```bash
node scripts/firebase-setup/10-deploy-firestore-rules.mjs --project <id>
```

It publishes `frontend/firestore.rules` through the Firebase Rules API, so it always names its project. Do not use plain `firebase deploy` here: `frontend/.firebaserc` defaults to `co-parquesnacionales-cld-01a`, GTIC's existing hosting project. There are no composite indexes, Cloud Functions, or Storage rules to copy. To test the repo file locally first, run `yarn test:firestore-rules` from `frontend/`.

**Check:** "Published rules equal the repo file".

### Step 11. Create the Metrics API service account (Script)

```bash
node scripts/firebase-setup/11-metrics-api-service-account.mjs --project <id> \
  --key-out <path on the API server's secret mount>
```

It creates `dmt-metrics-api-firebase` with exactly two roles: `roles/firebaseauth.admin` (Firebase Authentication Admin) and `roles/datastore.user` (Cloud Datastore User). With `--key-out` it writes one key file there, readable only by its owner. It never removes roles; it stops and names any extra role so a person removes it.

Mount the key read-only, set `DMT_FIREBASE_SERVICE_ACCOUNT_FILE` to its path, and set `DMT_FIREBASE_PROJECT_ID=<id>`. Do not use the default Firebase Admin SDK account. The [Metrics API VM runbook](./metrics-api-vm-runbook.md#service-account-keys) covers mounting and rotation.

**Check:** "Roles are exactly" both roles; a downloads request does not return 503 `session_check_failed`.

### Step 12. Email action link (Google Support)

Only Google can set `notification.sendEmail.callbackUri`. The Console and API answer HTTP 400 `EMAIL_TEMPLATE_UPDATE_NOT_ALLOWED`; Blaze, custom email domains, and authorized domains do not lift it.

```bash
node scripts/firebase-setup/12-email-action-link.mjs --project <id> \
  --site https://test-priorizandolanaturaleza.parquesnacionales.gov.co --case-text
```

The script shows the current value and prints the [support case text](#5-support-case-text-english) with the project ID and number filled in. File it at [firebase.google.com/support](https://firebase.google.com/support) (Contact us, Authentication, email templates). Firebase Support is free on every plan. Others report a reply within a few business days, and every later change needs a new request.

**Check:** the script reports "Matches the site /auth/action page", and an authenticator set up on a mailbox behind an email scanner survives sign-out.

### Step 13. First super-admin (Script, after the person signs in)

The person signs in once with Google and sets up an authenticator. That creates their `users/{uid}` record. A project Owner then runs:

```bash
node scripts/firebase-setup/13-bootstrap-super-admin.mjs --project <id> --email <person>
```

It sets `role: super-admin`, `tier: 3`, `status: active`. It refuses if the person has not signed in or has no authenticator yet. The person signs out and back in with a code.

**Check:** the Admin console opens.

### Step 14. Test-only admin key (Script, test projects only)

```bash
node scripts/firebase-setup/14-release-tests-service-account.mjs --project <id> \
  --key-out <path on the tester's computer>
```

It creates `dmt-release-tests-admin` with the same two roles as step 11. Those are the minimum: the release tests create, update, sign out, and delete throwaway users (Authentication) and write and delete their records (Firestore). The tester sets `DMT_TEST_FIREBASE_ADMIN_KEY_FILE` to the path. Keep this key on the tester's computer only. See [What the test-only admin key does](#what-the-test-only-admin-key-does).

### Check everything at once

```bash
yarn firebase-setup:verify --project <id> --kind test \
  --site https://test-priorizandolanaturaleza.parquesnacionales.gov.co \
  --domain localhost --super-admin <person>
```

Without Yarn, run `node scripts/firebase-setup/verify-firebase-config.mjs` with the same options. It is read-only and prints pass or fail for each step. Use `--kind production` for a production project.

## 4. Switch-over runbook

| # | Step | Owner | How we know it worked |
| --- | --- | --- | --- |
| 1 | Create the project by following this guide | GTIC | `yarn firebase-setup:verify` passes every step but 12 and 13 |
| 2 | File the Google Support case | GTIC | Step 12 matches; an authenticator survives sign-out on a scanned mailbox |
| 3 | Send project ID and web config; mount the new key; set `DMT_FIREBASE_PROJECT_ID` on the API | GTIC | API starts; a downloads call with a new-project token is accepted |
| 4 | Set the test build's Firebase variables; publish the frontend `test` branch to Gitea | Spatial Lab | The built site contains the new project ID and none of Spatial Lab's |
| 5 | The first super-admin signs in and is bootstrapped | GTIC Owner, with the person | Admin console opens after a code sign-in |
| 6 | Run the auth tests against the GTIC site and API | Spatial Lab | Release gate passes |
| 7 | Remove Spatial Lab's Firebase key from GTIC's API | GTIC, confirmed by Spatial Lab | Search of the deployment finds no `dises-decision-making-tool` |

**Sequencing notes.**

- Do step 2 and wait for Google's reply before step 5. If people enrol first, scanners can remove all their authenticators at once.
- Steps 3 and 4 should happen close together. Once the API checks tokens against the new project, tokens from Spatial Lab's project fail until the site is rebuilt.

## 5. Support case text (English)

**Subject:** Please set the email action link (`notification.sendEmail.callbackUri`) on project `<GTIC PROJECT ID>`

```text
Hello,

We operate Firebase project <GTIC PROJECT ID> (project number <NUMBER>) for
Parques Nacionales Naturales de Colombia. Billing is enabled and
Authentication is upgraded to Identity Platform.

Please set notification.sendEmail.callbackUri on this project to:

  https://test-priorizandolanaturaleza.parquesnacionales.gov.co/auth/action

Why: our app uses TOTP multi-factor authentication. Firebase emails each
person a "you added 2-step verification" message with an undo link. Our
organization's email security scanners open that link automatically within
seconds. The default Firebase page applies the undo the moment it loads, so
the person's authenticator is removed before they see the email. Our page
at /auth/action asks for a click on a confirm button, so a scanner cannot
undo anything.

What we tried: setting this value in the Firebase Console and through the
Identity Toolkit API. Both return HTTP 400 EMAIL_TEMPLATE_UPDATE_NOT_ALLOWED.

Please also tell us whether this restriction can be lifted so that we can
change the value ourselves later, for example when the production host is
ready.

Thank you.
<NAME>, project Owner, <GTIC EMAIL>
```

**One case per Firebase project.** The email link target is a single value on each project, and Google applies each change as a separate request. If GTIC makes separate test and production projects, each needs its own case naming its own site's `/auth/action`. If they share one project, one case covers it, and every email links to that one site. GTIC's project layout decides which.

A Spanish version of this text is in the [Spanish setup guide](../../spanish/firebase-project-setup.md#5-texto-del-caso-de-soporte-español).

## 6. Setup scripts

All live in `frontend/scripts/firebase-setup/`, take `--project`, support `--dry-run`, are safe to repeat, and never print keys or tokens.

| Script | Step | What it does | Changes anything? |
| --- | --- | --- | --- |
| `00-check-prerequisites.mjs` | 0 | Node, gcloud, sign-in, Owner permissions, billing, key policy | No |
| `01-add-firebase.mjs` | 1 | Adds Firebase to an existing Google Cloud project | Only if missing |
| `02-link-billing.mjs` | 2 | Links the billing account you name | Only with `--billing-account` |
| `03-enable-apis.mjs` | 3 | Turns on the 9 APIs | Only missing ones |
| `04-upgrade-identity-platform.mjs` | 4 | Identity Platform upgrade | Only if not upgraded |
| `05-google-sign-in.mjs` | 5 | Checks Google sign-in; sets Email/Password on or off | Email/Password only |
| `06-enable-totp.mjs` | 6 | TOTP on, 5 intervals, SMS off | Only if different |
| `07-authorized-domains.mjs` | 7 | Adds the named hosts and the project's sign-in hosts | Adds only |
| `08-register-web-app.mjs` | 8 | Default Hosting site, one web app, writes the build values file | Only if missing |
| `09-create-firestore.mjs` | 9 | Native-mode database with delete protection | Only if missing |
| `10-deploy-firestore-rules.mjs` | 10 | Publishes `firestore.rules` | Only if different |
| `11-metrics-api-service-account.mjs` | 11 | Account, two roles, optional key | Adds only |
| `12-email-action-link.mjs` | 12 | Shows the action link; prints the case text | No |
| `13-bootstrap-super-admin.mjs` | 13 | Sets role, tier, status on an existing record | Only if different |
| `14-release-tests-service-account.mjs` | 14 | Test-only account, two roles, optional key | Adds only |
| `verify-firebase-config.mjs` (`yarn firebase-setup:verify`) | all | Pass or fail per step | No |

The older admin scripts still apply once the project exists. They now require `FIREBASE_PROJECT_ID` and have no default: `enable-totp-mfa.mjs` (same as step 6), `reset-totp-mfa.mjs` (removes one person's authenticator and ends their sessions), and `backfill-user-directory.mjs` (not needed on a fresh project).

### What the test-only admin key does

The release tests (`test-accounts.ts`) use it with the Admin SDK (Google's server-side Firebase library) to create throwaway users at `dmt-test-<hex>@dmt-test.invalid`. The addresses end in `.invalid`, so no real inbox exists. The tests write their `users/{uid}` records and delete everything afterward. They then sign in with each account's email and password through the normal client library. This key never goes on a server.

## 7. Decisions already made

- **Everyone re-enrols.** No accounts are imported.
- **GTIC owns the project from the start.** GTIC files the Support case and runs the project afterward. Spatial Lab hands over this guide and the scripts.
- **Email/Password provider:** on in a test project, off in production (step 5).
- **Production Support case:** one case per Firebase project (section 5).

GTIC's own choices, which Spatial Lab does not need to know: which Google Cloud project and organization, who the project Owners are, where Firestore is located, the billing account, and whether test and production get separate Firebase projects.
