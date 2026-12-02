[← Back to handoff overview](./README.md)

# Cybersecurity and Data Protection

> **Status: repository-derived, verified against current source code.** Production policy, infrastructure ownership, and Colombian institutional security requirements still need Parques IT decisions — see [Security decisions requested](#security-decisions-requested-from-parques-it).

## Security overview

The active application is an Angular single-page application hosted by Vercel. It uses Firebase Authentication for Google sign-in, Cloud Firestore for access and authorization records, public-read Vercel Blob storage for geospatial assets and generated outputs, and a FastAPI service for custom-area metrics. A legacy R/Shiny and Node/PostgreSQL implementation remains in the repository but is not part of the current production path.

**The core policy question for this handoff:** the current design protects _writes_ far more strongly than _reads_.

|                                                                 | Current protection                                                                                            |
| --------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------- |
| Privileged writes (manifest publishing, Firestore role changes) | Server-side authorization: Firebase ID-token verification + Firestore role check + explicit deployment flags. |
| Reads (geospatial assets, custom-polygon metrics)               | Reachable without application authentication — protected only by being unlisted, not by an access check.      |

Parques IT must decide whether this public-read research-data model is acceptable, or whether data and computation must be restricted to approved users.

## Current trust boundaries

```mermaid
flowchart TB
    User["User browser"]
    Vercel["Vercel-hosted Angular application"]
    Firebase["Firebase Authentication"]
    Firestore["Cloud Firestore access records"]
    Blob["Vercel Blob public-read assets"]
    Metrics["FastAPI custom-area metrics service"]
    Publish["Retired style-editor publisher (not a GTIC workflow)"]

    User --> Vercel
    User --> Firebase
    User --> Firestore
    User --> Blob
    User -->|"Request custom-area metrics"| Vercel
    Vercel --> Metrics
    User -->|"Authenticated manager request"| Publish
    Publish --> Firestore
    Publish --> Blob
```

## Controls confirmed in the repository

- Firebase Google sign-in supplies user identity; Firestore user records determine application tier and administrative privileges. (The Google sign-in service also contains a demo/stub fallback path used only when Firebase is disabled — that fallback is not the production path and should not be cited as evidence of real authentication.)
- Firestore security rules validate protected record shapes and deny unmatched access by default.
- Every new account must set up an authenticator (TOTP, a time-based 6-digit code) before getting access beyond the public product. Nobody can approve their own SIRAP request, admins included, and only super-admins change roles and account status.
- The leftover manifest-publishing endpoint (retired style editor) still verifies a Firebase identity token, checks the corresponding Firestore role, and requires explicit deployment flags before allowing a write. It is not a GTIC operator workflow.
- Privileged Blob and Firebase server credentials are expected through environment variables and excluded from source control. Credentials and other confidential configuration values must never be copied into handoff documentation.
- Manifest publication creates archived versions that support rollback of the active manifest.
- Backend requests use typed validation and reject unsupported geometry types and unknown metric identifiers.

<a id="findings-and-risk-register"></a>
## Findings and risk register

Each finding below combines what was found, why it matters, the likelihood/impact assessment, and the owner who needs to act — merged into one table so nothing is tracked twice.

## Priority decisions

- Accept public unauthenticated reads of published geospatial assets, or require private authenticated delivery (SEC-01).
- Choose the metrics API’s long-term home and whether it stays unauthenticated (SEC-02).
- Keep Firebase Google sign-in, or require a Parques institutional identity provider.
- Build GTIC's own Firebase project (Owners, billing, authorized domains, backups) — see the [Firebase project setup guide](./reception/firebase-project-setup.md) and the access notes later on this page. Likelihood/impact ratings in the register below are unchanged.

| ID     | Finding                                                                                                                      | Why it matters                                                                                                                                       | Likelihood / impact                                               | Required response                                                                                                             | Owner to confirm                             |
| ------ | ---------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------- |
| SEC-01 | Geospatial assets are publicly readable by URL.                                                                              | Conflict, Indigenous-territory, species, or consultation-related datasets may need a policy decision even when technically sourced from public data. | High likelihood by design; impact depends on data classification. | Parques IT approves public access, or requires private storage with authenticated delivery.                                   | Parques information security and data owners |
| SEC-02 | The custom-polygon metrics endpoint has no application authentication or rate limit.                                         | Repeated complex requests could exhaust CPU/memory or increase operating cost.                                                                       | Moderate likelihood and impact.                                   | Add an API gateway or reverse proxy with authentication, request limits, timeouts, polygon complexity limits, and monitoring. | Application team and infrastructure owner    |
| SEC-03 | Many application tiers are enforced in the interface rather than at the asset boundary.                                      | A control hidden in the browser does not prevent direct access to a public URL.                                                                      | Depends on data classification per asset.                         | Define which capabilities and datasets truly require server-side authorization.                                               | Application team                             |
| SEC-04 | Production security headers are not explicitly configured in the repository.                                                 | Missing browser protections increase exposure to clickjacking, content injection, and content-type confusion.                                        | Moderate likelihood, low-to-moderate impact.                      | Add baseline headers; introduce Content Security Policy in report-only mode before enforcement.                               | Application team                             |
| SEC-05 | No dependency scanning, security alerting, incident-response runbook, or disaster-recovery plan was found in the repository. | Vulnerabilities or operational incidents may go undetected or be handled inconsistently.                                                             | Moderate likelihood, high operational impact.                     | Assign owners; define scanning, alerting, credential rotation, backup, recovery, and escalation procedures.                   | Parques IT and project leadership            |
| —      | Compromise of Blob write or Firebase administrative credentials                                                              | Lower likelihood, but critical impact if it happens.                                                                                                 | Low likelihood, critical impact.                                  | Use a Parques-managed secrets vault, least privilege, documented rotation, audited publishing activity.                       | Parques IT                                   |

<a id="security-decisions-requested-from-parques-it"></a>
## Security decisions requested from Parques IT

- Is public, unauthenticated access acceptable for every currently published geospatial layer and generated output?
- Must the application use a Parques institutional identity provider instead of Firebase Google sign-in?
- Should the metrics service be public, authenticated through an API gateway, restricted by network policy, or hosted entirely inside Parques infrastructure?
- Who owns Blob storage, server credentials, backups, monitoring, vulnerability management, and incident response after handoff? (GTIC owns its Firebase project from the start.)
- What retention, audit, encryption, data-classification, and Colombian privacy requirements apply to user records, logs, and planning datasets?
- Is Vercel an approved production platform, and which WAF, header, TLS, domain, and availability standards must apply?

<details>
<summary>Detailed repository evidence</summary>

- Authentication and tier mapping: `frontend/src/app/core/services/auth.service.ts`
- Firebase client integration: `frontend/src/app/core/services/firebase-client.service.ts`
- Google identity flow (production path; also contains a demo/stub fallback used only when Firebase is disabled): `frontend/src/app/features/auth/services/google-identity.service.ts`
- Firestore authorization policy: `firestore.rules`
- Retired style-editor publisher (not a GTIC workflow): `frontend/api/dev/manifest-style-publish.ts`
- Manifest validation and rollback: `frontend/layer-manifest/validate-manifest.mjs`, `frontend/layer-manifest/rollback-manifest.mjs`
- Frontend routing to the metrics service: `frontend/vercel.json`
- FastAPI entry point and CORS policy: `backend/app/main.py`
- Polygon request validation: `backend/app/models.py`, `backend/app/polygon_metrics.py`
- CI checks: `.github/workflows/ci.yml`
- Related architecture references: `docs/architecture/data-flow-and-blob-storage.md`, `docs/handoffs/parques-it-auth-blob-storage-eng.md`, `docs/gtic-system-architecture-slides.md`

</details>

<a id="firebase-project-setup-and-access"></a>
## Firebase project setup and access

GTIC (Grupo de Tecnologías de Información y Comunicaciones) creates and owns its own Firebase project from the start. Nothing is transferred from Spatial Lab's project, `dises-decision-making-tool`, and no accounts are imported: everyone signs in and sets up an authenticator again. The step-by-step procedure, the switch-over runbook, and the Google Support case text are in the [Firebase project setup guide](./reception/firebase-project-setup.md). This section covers what that guide does not: who controls what, how accounts get access, and backups.

This does not close the still-open policy question of whether Google sign-in should later be replaced by an institutional identity provider. It is also not a capacity study: **no Firebase load, quota, or saturation tests have been run**, and this section does not claim any.

Do not copy Admin SDK keys, service-account JSON, or other privileged credentials into this document, tickets, or chat. The Angular web config (`projectId` and other public client fields) is not a privileged secret. Treat Admin credentials as vault material only. Spatial Lab never holds a key for GTIC's project.

Spatial Lab's own project, `dises-decision-making-tool`, is the history this setup copies. Older sign-in flow notes live in [`parques-it-auth-blob-storage-eng.md`](../parques-it-auth-blob-storage-eng.md); that file is superseded for architecture and should be used only as background.

There are two different "owner" roles, and Parques needs both:

| Layer | What it controls | Where it lives |
| --- | --- | --- |
| Google Cloud / Firebase **project Owner** | Billing, authorized domains, Auth providers, Firestore rules deploys, exports, IAM | Firebase Console / Google Cloud IAM |
| In-app **super-admin** | Assign roles and SIRAP regions, appoint SIRAP regional admins, reset lost authenticators | Cloud Firestore `users/{uid}` |

### 1. Project Owners and billing

GTIC chooses the Google Cloud project, its name and ID, where it sits in GTIC's organization, who the Owners are, and the billing account. Spatial Lab does not need to know any of these (guide steps 1 and 2).

- Name at least two GTIC Google accounts as **Owner**. Prefer institutional accounts, not personal Gmail, if Parques policy requires it. Owner is enough; do not invent extra custom roles unless Parques IAM policy says otherwise.
- Link a GTIC billing account (Blaze plan). The Identity Platform upgrade that authenticator setup needs only runs on a billed project.
- Confirm who receives budget alerts, and that invoices go to a Parques cost center.
- Do not store billing account numbers, payment instruments, or API keys in this handoff.
- Verify an Owner can open Authentication, Firestore, Billing, and IAM.

### 2. Authorized domains

In Firebase Authentication → Settings → Authorized domains, keep only the hosts that should be allowed to complete Google sign-in. The guide's step 7 adds them with a script, which only adds and never removes:

- `localhost` (local development; test projects only)
- The project's own `<site>.firebaseapp.com` and `<site>.web.app` (Firebase's sign-in helper pages; they exist once step 8 creates the default Hosting site)
- GTIC's test site, `test-priorizandolanaturaleza.parquesnacionales.gov.co`
- The production host, added the same way when it exists. Do not add a domain that is still 404.

After the list is correct, have a GTIC Owner complete a Google sign-in on the site and on localhost. A domain missing from this list looks like a broken login, not an application bug.

### 3. Review Authentication and Firestore

- **Identity** is Firebase Authentication (Google sign-in). **Authorization** is Cloud Firestore. Signing in does not by itself grant decision-maker, manager, or admin privileges.
- Leave the Google sign-in provider enabled until Parques formally chooses a different identity provider. The Email/Password provider is on in a test project and off in production (guide step 5).
- GTIC deploys `firestore.rules` from this repository with guide step 10. Rules deny unmatched access by default.
- Principal collections to know (do not paste document contents into tickets):

| Collection | Purpose |
| --- | --- |
| `accessRequests/{uid}` | Retired account-approval requests. Old documents stay stored; rules deny all client access |
| `users/{uid}` | User records: `status`, `tier`, `role`, SIRAP grants, `mfaEnrolledAt` (the person's own authenticator-setup time) |
| `userDirectory/{uid}` | Name and email row for each active user, written only by that person at sign-in |
| `sirapAccessRequests/{uid}_{sirapId}` | Per-region SIRAP data-access requests |
| `users/{uid}/savedSolutionScenarios/{id}` | Signed-in users' saved scenarios (user data; include in backups) |
| `mail` | Reserved for admin-notification documents; nothing in the app writes it now, and client access is denied by rules |

- Privileged server credentials (Firebase Admin / service accounts) stay in a Parques secrets vault.
- The Metrics API reads Firebase with its own dedicated service account, `dmt-metrics-api-firebase`, which holds only Firebase Authentication Admin and Cloud Datastore User. Guide step 11 creates it. Mounting and rotation are in the [Metrics API VM runbook](./reception/metrics-api-vm-runbook.md#service-account-keys).

### 4. How accounts get access

Google identity and application access are separate. Nobody approves ordinary accounts.

- **New accounts.** The user signs in with Google, which creates their own default `users/{uid}` record (`role: user`, `tier: 2`, `status: active`, no regions). They must then set up an authenticator before getting access beyond the public tier. Rules let a person create only that default record, and nobody can approve themselves, admins included.
- **Roles and account status.** Only super-admins change roles and account status.
- **SIRAP data access.** After setup, the user can request Orinoquía and/or Eje Cafetero. A super-admin, or a regional admin for that SIRAP, approves or denies the region. A regional admin can grant a region only to someone who already holds one of their regions or has a pending request for it. Denial removes that region from `allowedSirapIds` without deleting the Google account.
- **Account-level block.** Set `users/{uid}.status` to `denied`; the person's next sign-in ends with an "account is not active" message. The Admin console has no control for it, so a super-admin or project Owner does it in Firestore Console. Do not leave someone you mean to block as `status: active`.
- **Lost or removed authenticator.** A super-admin resets it from the Admin console after verifying identity. See [Resetting a lost authenticator](./reception/service-users-and-permissions.md#resetting-a-lost-authenticator).
- Regional SIRAP admins **cannot** change roles or reset authenticators. They can only grant or revoke SIRAP regions they administer.

### 5. First super-admin and promoting Parques staff

A new GTIC project starts with no super-admin, so a project Owner bootstraps the first one with guide step 13.

- The person signs in once with Google and sets up an authenticator (the first sign-in creates their `users/{uid}` record). A project Owner then runs `13-bootstrap-super-admin.mjs --project <id> --email <person>`, which sets `role: super-admin`, `tier: 3`, `status: active`. It refuses if the person has not signed in or has no authenticator yet. The person signs out and back in with a code. Do not share their uid in this document.
- Then that super-admin promotes everyone else from the Admin console by choosing the **Super admin** role.
- Promote at least two GTIC super-admins so one departure cannot lock role changes and authenticator resets.
- Tier 3 (Manager) belongs to super-admins only; every other active role is tier 2 (Decision Maker). The separate `science_publisher` role is retired.

### 6. SIRAP regional admins versus global admin

These are application roles in `users/{uid}`, not Google Cloud IAM roles.

| Role | Firestore signals | What they can do | What they cannot do |
| --- | --- | --- | --- |
| Global / super-admin | Active user with `role: super-admin` (older records: `isSuperAdmin`, `isAdmin`, or `role: admin`) | Change roles and account status, assign other super-admins, assign regional admins, grant or revoke any SIRAP, reset another person's lost authenticator | Approve their own SIRAP request; reset their own authenticator |
| SIRAP regional admin | Active user with `role: sirap-admin` and `administeredSirapIds` set (and not a super-admin) | List active users who hold an administered SIRAP and read one with a pending request for it; grant a region only to someone who holds one of theirs or has a pending request for it; deny or revoke SIRAP access **only** for those regions | Change roles directly or super-admin flags; reset authenticators; administer a SIRAP they were not assigned |
| SIRAP user | Active user with `role: sirap-user` and `allowedSirapIds` only | Use the SIRAP product line for granted regions | Administer anyone else |

Assign regional admins by writing `administeredSirapIds` to `orinoquia` and/or `eje-cafetero`. Eight SIRAP labels exist in the product; **only Orinoquía and Eje Cafetero currently have published data**, and Firestore rules only accept those two IDs.

A regional admin is not a Cloud project Owner. Do not grant Google Cloud Owner to people who only need to approve regional access requests.

### 7. Backups and exports

No Firebase backup/restore drill is documented in this repository today. A new project has none of this configured, so GTIC should, before go-live:

- Enable or confirm scheduled **Cloud Firestore managed exports** to a Parques-owned Cloud Storage bucket. Include subcollections (saved scenarios).
- Export Authentication users if Parques identity/retention policy requires a copy of Google-linked accounts.
- Confirm whether Firestore point-in-time recovery is on; enable it if Parques RPO requires it.
- Store exports in a private Parques bucket — not in public Vercel Blob.
- Record who can run a restore, and test one restore into a non-production project if Parques disaster-recovery policy requires it.

This is backup hygiene, not a load test, and it does not measure Auth or Firestore quotas under concurrent users.

### 8. Switching over from Spatial Lab's project

GTIC's project depends on nothing in Spatial Lab's. The switch-over runbook is in section 4 of the [setup guide](./reception/firebase-project-setup.md#4-switch-over-runbook). Before go-live, GTIC confirms:

- The deployed API and the built site name GTIC's project ID. A search of the deployment finds no `dises-decision-making-tool`.
- Spatial Lab's Firebase key is removed from GTIC's API.
- A GTIC Owner has signed in to the app, bootstrapped a super-admin (step 13), and decided a test SIRAP access request, granting and revoking one SIRAP region.
- The Google Support case for the email action link is answered (guide step 12) before anyone sets up an authenticator.

Spatial Lab keeps its own project for its own use. Saved scenarios in that project stay there. Keep this section as the operator record.
