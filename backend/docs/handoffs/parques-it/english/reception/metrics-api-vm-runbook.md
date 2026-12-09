[← Back to E3-FO-35 documentation set](./README.md)

# Metrics API VM Runbook

This runbook sets up the Metrics API on a fresh virtual machine (VM), including the Blob URL Signing Service (`POST /downloads/signed-url`). It is written for the GTIC (Grupo de Tecnologías de Información y Comunicaciones) operator who will host the service.

The Metrics API is ready when the release tests pass against the new host:

```bash
DMT_TEST_SERVICE_URL=https://<api-host> npm run test:gate
```

Terms follow the [architecture glossary](../../../../architecture/glossary.md). The Private Layer Bucket is the Google Cloud Storage (GCS) bucket `pnn-priorizando-la-naturaleza`. The Signable File Registry (formerly "Download Catalog") is the server-side list of file keys the service may sign, each tagged national or one SIRAP region. The Runtime Catalog is the published JSON the web app loads to find its files. The registry's file name, `download-catalog.json`, and its setting, `DMT_DOWNLOAD_CATALOG_PATH`, keep the old name for now.

Never paste key contents, tokens, or `.env` values into tickets, chat, logs, or this repository. Refer to variables by name only.

## What you need before you start

| Item | Who provides it | Used in |
| --- | --- | --- |
| A DNS name for the API, for example `api.<gtic-domain>` | GTIC | Step 3 and the release gate |
| The web address of the DISES Web App, for example `https://decision-making-tool-tau.vercel.app` | Spatial Lab | Step 5 (`DMT_CORS_ORIGINS`) and the bucket CORS rule |
| GCS signer key: JSON key for a service account with only Storage Object Viewer on the Private Layer Bucket | GTIC (bucket owner) | Step 6 |
| Firebase key: JSON key for the dedicated `dmt-metrics-api-firebase` service account with only Firebase Authentication Admin and Cloud Datastore User on the Firebase project | GTIC (project Owner), from [setup guide step 11](./firebase-project-setup.md#step-11-create-the-metrics-api-service-account-script) | Step 6 |
| The repository commit to deploy | Spatial Lab | Step 4 |

See [Service-account keys](#service-account-keys) for how to create both keys with the smallest permissions.

## VM shape

| Setting | Value |
| --- | --- |
| Operating system | Ubuntu Server 22.04 or 24.04 LTS (long-term support), x86-64 |
| Size | Minimum 4 vCPU and 8 GB RAM. Recommended 8 vCPU and 16 GB RAM. See [system-administration.md](./system-administration.md#hardware-sizing). |
| Disk | At least 40 GB: about 20 GB of runtime artifacts plus the Docker image and OS |
| Inbound ports | `22` from the admin network only, `80` and `443` from anywhere. Do not expose `8000`. |
| Outbound | HTTPS (443) to the internet. The service calls `www.googleapis.com`, `oauth2.googleapis.com`, `firestore.googleapis.com`, `identitytoolkit.googleapis.com` (authenticator resets), and `aagibolq28slyfof.public.blob.vercel-storage.com`. Image builds also reach Docker Hub and PyPI. |
| Clock | NTP (Network Time Protocol) sync on. Signed links and token checks use the server clock. |

Block port `8000` in the cloud provider's firewall. Docker-published ports bypass `ufw` on the VM itself, so a `ufw` rule alone does not close it.

## Setup steps

Run every command on the VM unless the step says otherwise. Commands assume the repository lives at `/opt/dmt`.

1. **Check the clock.**

   ```bash
   timedatectl
   ```

   Expect `System clock synchronized: yes`. If not, run `sudo timedatectl set-ntp true`.

2. **Install Docker Engine and the Compose plugin**, then start Docker on boot so the container comes back after a reboot.

   Follow Docker's Ubuntu instructions (https://docs.docker.com/engine/install/ubuntu/), then:

   ```bash
   sudo systemctl enable --now docker
   docker compose version
   ```

3. **Install Caddy (a TLS reverse proxy) and point it at the API.** Follow https://caddyserver.com/docs/install#debian-ubuntu-raspbian, then replace `/etc/caddy/Caddyfile` with:

   ```text
   api.<gtic-domain> {
       reverse_proxy 127.0.0.1:8000
   }
   ```

   ```bash
   sudo systemctl reload caddy
   ```

   Caddy requests and renews the certificate automatically once the DNS name points at the VM and ports 80 and 443 are open. Use another reverse proxy if GTIC prefers; it only needs to terminate TLS and forward to `127.0.0.1:8000`.

4. **Get the code** at the commit Spatial Lab names.

   ```bash
   sudo git clone https://github.com/DISES-CI-UCSB/decision-making-tool.git /opt/dmt
   sudo chown -R "$USER" /opt/dmt
   cd /opt/dmt
   git checkout <release-commit>
   ```

5. **Create `backend/.env`** from the example and fill it in. See [Environment variables](#environment-variables).

   ```bash
   cp backend/.env.example backend/.env
   chmod 600 backend/.env
   nano backend/.env
   ```

   At minimum, set `DMT_CORS_ORIGINS` to the DISES Web App address. Keep the key-file and catalog paths from the example. Leave `FIREBASE_SERVICE_ACCOUNT_JSON` and `DMT_GCS_SERVICE_ACCOUNT_JSON` empty.

6. **Install the two keys as read-only files.** Compose mounts `backend/secrets/` read-only at `/run/secrets/dmt` inside the container. Copy each downloaded key to the VM (for example with `scp`), then:

   ```bash
   sudo install -d -m 0750 -o root -g 10001 backend/secrets
   sudo install -m 0440 -o root -g 10001 ~/firebase-key.json backend/secrets/firebase-admin.json
   sudo install -m 0440 -o root -g 10001 ~/gcs-signer-key.json backend/secrets/gcs-signer.json
   shred -u ~/firebase-key.json ~/gcs-signer-key.json
   ```

   Group `10001` is the container's `appuser`, so the files stay readable if the container later runs as that user. `backend/secrets/` is ignored by Git and by the Docker build, so keys never enter a commit or an image.

7. **Build the image and hydrate the runtime artifacts.** The first hydrate takes about 15 to 25 minutes. On Kubernetes, skip steps 7 and 8; the container does them on first boot. See [Kubernetes and other container platforms](#kubernetes-and-other-container-platforms).

   ```bash
   GIT_SHA=$(git rev-parse HEAD) docker compose -f backend/docker-compose.yml build
   docker compose -f backend/docker-compose.yml run --rm backend hydrate
   ```

   `GIT_SHA` is the commit `GET /version` reports; without it the API reports `unknown`.

   Since UCS-410 every runtime artifact carries the species list its custom-area species numbers count: the science team's summary-CSV species minus the 6 with no modelled range, 8,123 for catalog 3.8.0, pinned in `backend/layer-manifest/release-contract.json`. An artifact hydrated before that, or from another pinned list, still loads, but its species richness, threatened, endemic, and % of National Species Total come back unavailable (`species_universe_unavailable`). Rerun this step after updating to such an image. `/ready` shows the list under `artifact_state.metadata.species_universe`.

8. **Build the Signable File Registry.** This merges every Runtime Catalog listed in the Runtime Catalog Release Index (today catalog 3.8.0: the national `catalog-v3-8-0` and SIRAP `sirap-2026-12-08-v8` manifests) into `backend/runtime-artifacts/download-catalog.json`, which `DMT_DOWNLOAD_CATALOG_PATH` points at. Without `--release-index-url`, the index comes from `DMT_CATALOG_RELEASE_INDEX_URL`, which the image sets to the GTIC 3.8.0 index on the public bucket (`catalog-releases/3.8.0-test-site-stage-b/`).

   ```bash
   docker compose -f backend/docker-compose.yml run --rm backend python -m scripts.build_download_catalog
   ```

   Expect a last line like `wrote /backend/runtime-artifacts/download-catalog.json: objects=4054 eje-cafetero=804 national=2926 orinoquia=324` (counts measured for 3.8.0 on 9 December 2026). Any `conflicting=` count means a key is tagged with two regions; those keys are always refused. Report it to Spatial Lab.

   **While two web apps use one API on different catalog releases**, for example during a switch from 3.7.1 to 3.8.0, build the registry from both indexes, or the web app still on the older release cannot download its regional files. Repeat `--release-index-url`:

   ```bash
   docker compose -f backend/docker-compose.yml run --rm backend python -m scripts.build_download_catalog \
     --release-index-url https://aagibolq28slyfof.public.blob.vercel-storage.com/catalog-releases/3.7.1/catalog-release-index.json \
     --release-index-url https://aagibolq28slyfof.public.blob.vercel-storage.com/catalog-releases/3.8.0/catalog-release-index.json
   ```

   For 3.7.1 plus 3.8.0, expect `objects=7709`. Rebuild with only the new index once every web app loads it.

   Step 7 builds the regional custom-area kits from the SIRAP release the same index names (its `sirap-...` batch, today `sirap-2026-12-08-v8`) and rewrites them on every run. After a catalog release changes that batch, rerun step 7; a kit from another release downloads every source again by itself.

   If Spatial Lab sends a registry file instead, copy it to `backend/runtime-artifacts/download-catalog.json`. The service reloads the registry when the file changes; no restart is needed.

9. **Start the service.**

   ```bash
   docker compose -f backend/docker-compose.yml up -d
   ```

10. **Check it on the VM.**

    ```bash
    curl -fsS http://127.0.0.1:8000/health
    curl -fsS http://127.0.0.1:8000/ready
    curl -fsS http://127.0.0.1:8000/version
    docker inspect --format '{{.State.Health.Status}}' "$(docker compose -f backend/docker-compose.yml ps -q backend)"
    curl -s -o /dev/null -w '%{http_code}\n' -X POST http://127.0.0.1:8000/downloads/signed-url \
      -H 'content-type: application/json' \
      -d '{"object_name":"inputs/reference/ramsar/v0.1.0/ramsar.geojson"}'
    ```

    | Check | Pass | If it fails |
    | --- | --- | --- |
    | `/health` | HTTP 200 | `docker compose -f backend/docker-compose.yml logs --tail=100 backend` |
    | `/ready` | HTTP 200 | HTTP 503 means hydrate did not finish. Rerun step 7. |
    | `/version` | `git_sha` is the commit you built, `national_artifact_version` is set, and each `sirap_kits` entry names the SIRAP release of step 8 | `unknown` means the image was built without `GIT_SHA` (step 7). |
    | Container health | `healthy` (may read `starting` for the first 15 seconds) | Same logs command |
    | Signed-url with no sign-in | `401` | `503` means a key file or the catalog is missing or unreadable. Recheck steps 5, 6, and 8. |

    The `401` proves the service found both key files and the catalog. It does not prove the keys have the right permissions; the release gate does.

11. **Check it through TLS** from any machine.

    ```bash
    curl -fsS https://api.<gtic-domain>/health
    ```

12. **Run the release gate** from a tester workstation, not the VM. See [Verification](#verification-release-gate).

13. **Turn on uptime monitoring.** See [Uptime](#uptime).

## Environment variables

Names only. Set them in `backend/.env` on the VM. Container paths are the defaults in [`backend/.env.example`](../../../../../backend/.env.example).

### Blob URL Signing Service

| Name | Set to | Required |
| --- | --- | --- |
| `DMT_FIREBASE_PROJECT_ID` | GTIC's Firebase project ID. Set it to the project you built with the [setup guide](./firebase-project-setup.md). | Yes |
| `DMT_GCS_BUCKET` | Private Layer Bucket name. Default `pnn-priorizando-la-naturaleza`. | Yes |
| `DMT_DOWNLOAD_CATALOG_PATH` | `/backend/runtime-artifacts/download-catalog.json` | Yes |
| `DMT_FIREBASE_SERVICE_ACCOUNT_FILE` | `/run/secrets/dmt/firebase-admin.json` | Yes |
| `DMT_GCS_SERVICE_ACCOUNT_FILE` | `/run/secrets/dmt/gcs-signer.json` | Yes |
| `FIREBASE_SERVICE_ACCOUNT_JSON` | Leave empty. Deprecated inline key; a key file wins when both are set. | No |
| `DMT_GCS_SERVICE_ACCOUNT_JSON` | Leave empty. Deprecated inline key; a key file wins when both are set. | No |
| `DMT_GCS_SIGNED_URL_TTL_SECONDS` | Signed-link lifetime. Default `900`; capped at 7 days. The release tests expect 15 minutes. | No |
| `DMT_GCS_URL_CACHE_TTL_SECONDS` | Signed-link cache. Default `600`. | No |
| `DMT_AUTH_CACHE_TTL_SECONDS` | Token-check cache. Default `300`. | No |

### Metrics API

| Name | Set to | Required |
| --- | --- | --- |
| `DMT_CORS_ORIGINS` | DISES Web App address, comma-separated if more than one | Yes |
| `DMT_ARTIFACT_REQUIRED` | `true` | Yes |
| `DMT_ARTIFACT_DIR`, `DMT_ARTIFACT_MANIFEST` | Keep the example values | Yes |
| `DMT_SOLUTION_CACHE_DIR`, `DMT_CUSTOM_POLYGON_JOB_DB` | Keep the example values | Yes |
| `MANIFEST_BLOB_URL`, `DMT_MANIFEST_URL` | Hydrate recipe manifest. Keep the example values unless Spatial Lab names a new catalog. | Yes |
| `DMT_AUTO_HYDRATE` | `true` builds missing runtime artifacts and the Signable File Registry in the background on start. The image defaults to `true`; `docker-compose.yml` defaults to `false` because steps 7 and 8 do it by hand. See [Kubernetes and other container platforms](#kubernetes-and-other-container-platforms). | No |
| `DMT_CATALOG_RELEASE_INDEX_URL` | Runtime Catalog Release Index the registry is built from; its `sirap-...` batch also picks the SIRAP release for regional custom areas. The image defaults to the GTIC 3.8.0 index on the public GCS bucket (`catalog-releases/3.8.0-test-site-stage-b/`). | No |
| `DMT_MESA_COVERAGE_REQUIRED`, `DMT_EXPECTED_COVERAGE_RELEASE_ID`, `DMT_EXPECTED_COVERAGE_CONTRACT_SHA256` | Keep the example values | No |
| `DMT_MAX_POLYGON_VERTICES`, `DMT_MAX_POLYGON_AREA_KM2`, `DMT_RATE_LIMIT_PER_MINUTE` | Keep the example values | No |
| `DMT_OPS_TOKEN` | Optional internal probe token. Leave empty unless Spatial Lab asks. | No |

The full Metrics API list is in [installation-configuration.md](./installation-configuration.md#backend-runtime).

## Kubernetes and other container platforms

On GKE (Google Kubernetes Engine) and other platforms where nobody runs steps 7 and 8, the image prepares itself. With `DMT_AUTO_HYDRATE=true` (the image default), every start checks for four outputs and builds the missing ones, in this order, in a background thread. An existing registry or SIRAP kit from another catalog release (not the one `DMT_CATALOG_RELEASE_INDEX_URL` names) is rebuilt too, and so is a national artifact or SIRAP kit that records no counted species list, or another one than the image pins (see step 7). Each keeps serving until the new one is written, and a rebuilt national artifact is loaded without a restart:

1. `download_catalog`: the Signable File Registry, `download-catalog.json` (seconds).
2. `national_artifact`: the national runtime artifact, `manifest.json`. Most of the time goes into building a 2.4 GB species bitset on one CPU core.
3. `sirap_eje-cafetero` and `sirap_orinoquia`: the regional SIRAP kits. `/ready` is already 200 while these build; regional custom areas use the national kit until they finish.

Measured on 26 November 2026 in Docker Desktop (12 CPUs, 8 GB): `/ready` returned 200 after 12 minutes, every step finished after 30 minutes, and the folder held 5.5 GB.

The API answers from the first second. `/health` returns 200 the whole time. `/ready` returns 503 until the national artifact loads, then 200 without a restart.

**Which build is running.** `GET /version` answers without logs: the image's commit (`git_sha`, from the `GIT_SHA` build arg that `backend/cloudbuild.yaml` sets to `$COMMIT_SHA`) and build time, the configured `DMT_CATALOG_RELEASE_INDEX_URL`, the release indexes the registry was built from, the national artifact's `artifact_version`, and each SIRAP kit's `release_id`. It holds no secrets.

**Reading progress without logs.** `GET /ready` carries a `bootstrap` object, also saved as `/backend/runtime-artifacts/bootstrap-status.json`:

| Field | Meaning |
| --- | --- |
| `status` | `running`, `succeeded`, `failed`, `not_needed` (everything was already present), or `disabled` |
| `step` | The output being built now, for example `national_artifact` |
| `progress` | The build's latest output line, for example `[hydrate] 6/8 species bitset` |
| `steps[]` | Each output with `already_present`, `pending`, `running`, `succeeded`, `failed`, or `skipped`, and its times |
| `error_summary` | One line per failed output: exit code and last output line. URL query strings are removed. |

A failed output stays failed until the next pod start, which retries only what is still missing.

**What to ask the platform for:**

- **A persistent volume at `/backend/runtime-artifacts`** (at least 20 GB). Without one, every pod restart downloads and rebuilds everything again.
- **Memory.** In the same test the container's working set stayed near 2.7 GiB through the build and after it, and peaked at 6.2 GB counting the Linux file cache. Ask for `resources.limits.memory` of at least 6 GiB, 8 GiB preferred, and report the current limit to Spatial Lab. A pod killed for memory restarts as `OOMKilled` and starts the build again.
- **Probes.** Liveness on `/health`. Readiness on `/ready`, which stays 503 for the whole first build, so traffic waits. Do not use `/ready` as the liveness probe, or Kubernetes kills the pod mid-build.

## Service-account keys

The service uses two separate service accounts because Firebase and the Private Layer Bucket are in different Google Cloud projects. Each key is a JSON key file with a `private_key` and `client_email`.

### GCS signer key: Storage Object Viewer on the Private Layer Bucket only

`GcsV4Signer` in [`backend/app/downloads/signer.py`](../../../../../backend/app/downloads/signer.py) signs each link on the VM with the key's own private key (Google Cloud Storage V4 signing). It makes no Google API call to sign. So:

- The service account needs **no** IAM signing permission: no Service Account Token Creator role and no `iam.serviceAccounts.signBlob`.
- A **JSON key file is required.** Keyless options such as an attached VM service account or workload identity do not work with the current code, because they have no local private key.
- A signed link carries the service account's own access. Google checks `storage.objects.get` when someone opens the link. Grant **Storage Object Viewer** (`roles/storage.objectViewer`) on the bucket only, not on the project. It allows reading and listing objects, and nothing else.
- The bucket stays private. Do not add `allUsers` or `allAuthenticatedUsers`.

Request to GTIC, run by a bucket-project admin (replace `<project>`):

```bash
gcloud iam service-accounts create dmt-url-signer --project=<project> \
  --display-name="DISES Blob URL Signing Service"
gcloud storage buckets add-iam-policy-binding gs://pnn-priorizando-la-naturaleza \
  --member="serviceAccount:dmt-url-signer@<project>.iam.gserviceaccount.com" \
  --role="roles/storage.objectViewer"
gcloud iam service-accounts keys create gcs-signer-key.json \
  --iam-account="dmt-url-signer@<project>.iam.gserviceaccount.com"
```

If the organization policy `iam.disableServiceAccountKeyCreation` blocks the last command, GTIC needs an exception for this one service account.

### Firebase key: Firestore and Authentication, no project administration

The service uses the key to:

- read `users/{uid}` in Firestore;
- look up the Firebase Authentication account for every new sign-in token, so a token from an ended session or a disabled account is refused;
- reset a person's authenticator when a super-admin asks: remove their second factors, end their sessions, and clear `users/{uid}.mfaEnrolledAt`.

Grant **Firebase Authentication Admin** (`roles/firebaseauth.admin`) and **Cloud Datastore User** (`roles/datastore.user`) on the Firebase project to a dedicated service account. Without them, downloads return 503 `session_check_failed` and resets return 503 `account_update_failed`. Do not reuse the default Firebase Admin SDK account, which can also change project settings, security rules, and other Firebase products.

The [Firebase project setup guide](./firebase-project-setup.md#step-11-create-the-metrics-api-service-account-script), step 11, does this with one script. Run it from `frontend/` as a GTIC project Owner, writing the key straight to the VM's secret mount or a safe path you copy from:

```bash
node scripts/firebase-setup/11-metrics-api-service-account.mjs --project <id> --key-out <path>
```

The manual equivalent, with `<id>` as GTIC's Firebase project ID:

```bash
gcloud iam service-accounts create dmt-metrics-api-firebase --project=<id> \
  --display-name="DISES Metrics API Firebase access"
gcloud projects add-iam-policy-binding <id> \
  --member="serviceAccount:dmt-metrics-api-firebase@<id>.iam.gserviceaccount.com" \
  --role="roles/firebaseauth.admin"
gcloud projects add-iam-policy-binding <id> \
  --member="serviceAccount:dmt-metrics-api-firebase@<id>.iam.gserviceaccount.com" \
  --role="roles/datastore.user"
gcloud iam service-accounts keys create firebase-key.json \
  --iam-account="dmt-metrics-api-firebase@<id>.iam.gserviceaccount.com"
```

Firestore IAM cannot limit access to one collection, so these roles can read and write every Firestore document and Authentication account in the project. They cannot deploy security rules, change project settings, or reach other Google Cloud services.

### Rotating a key with overlap

Rotate each key at least yearly and whenever someone who held it leaves. The service notices a changed key file on the next request; no restart is needed.

1. Create a new key for the same service account. The old key keeps working.
2. Install it over the old file:

   ```bash
   sudo install -m 0440 -o root -g 10001 ~/gcs-signer-key.json backend/secrets/gcs-signer.json
   shred -u ~/gcs-signer-key.json
   ```

3. Run the release gate.
4. For the GCS signer key, wait at least `DMT_GCS_SIGNED_URL_TTL_SECONDS` (15 minutes by default). Links signed with the old key stop working the moment that key is disabled.
5. Disable the old key in IAM. Delete it a week later if nothing broke.

## Verification: release gate

The release tests are the acceptance check. Run them from a tester workstation with the repository checked out at the same commit as the VM:

```bash
npm ci
DMT_TEST_SERVICE_URL=https://api.<gtic-domain> npm run test:gate
```

In PowerShell:

```powershell
$env:DMT_TEST_SERVICE_URL = 'https://api.<gtic-domain>'
npm run test:gate
```

The gate needs the test-only Firebase Admin key on the workstation (created by [setup guide step 14](./firebase-project-setup.md#step-14-test-only-admin-key-script-test-projects-only), test projects only), at the repository root or at the path in `DMT_TEST_FIREBASE_ADMIN_KEY_FILE`. That key creates throwaway test accounts. It is a different key from the two on the VM and never goes on the VM. Other test overrides (`DMT_TEST_GCS_BUCKET` and the `DMT_TEST_*_OBJECT` names) are in [`tests/support/downloads/service-config.ts`](../../../../../tests/support/downloads/service-config.ts).

Pass means the command exits `0` and reports the release gate as passed. Do not send traffic to the new host until it does.

## Uptime

What is already in place:

- `restart: unless-stopped` in [`backend/docker-compose.yml`](../../../../../backend/docker-compose.yml) restarts the container after a crash, and after a reboot because step 2 enables Docker on boot.
- The image `HEALTHCHECK` in [`backend/Dockerfile`](../../../../../backend/Dockerfile) polls `/health` every 30 seconds and marks the container `unhealthy` after three failures.

Docker does not restart an `unhealthy` container by itself, and nothing above alerts a person. Add an external uptime check that emails or pages someone.

Recommended: a **Google Cloud Monitoring uptime check**, since GTIC already runs Google Cloud.

1. In the Google Cloud console, open Monitoring, then Uptime checks, then Create uptime check.
2. Protocol HTTPS, host `api.<gtic-domain>`, path `/health`, check every 5 minutes from at least three regions.
3. Create an alerting policy on that check that notifies the on-call email or chat channel.
4. Add a second check on `/ready`. A failing `/ready` with a passing `/health` means the artifacts are missing or broken, not that the process is down.

Any external monitor works if it alerts a named person, for example UptimeRobot or Better Stack. GTIC chooses the tool and the on-call contact.

## Dry run before handoff

Not run yet. It needs GTIC's GCS signer key and a fresh VM. Steps:

1. Create a throwaway Ubuntu VM with the [VM shape](#vm-shape) above.
2. Follow [Setup steps](#setup-steps) 1 to 10 exactly as written, with GTIC's GCS signer key and a Firebase key. Note the time each step takes and any command that needed changing.
3. If no DNS name is ready, skip steps 3 and 11. Open port `8000` to the tester's IP only, and run the gate with `DMT_TEST_SERVICE_URL=http://<vm-ip>:8000`.
4. Run the release gate. Record the result and total duration.
5. Fix this runbook wherever a step was wrong or missing.
6. Destroy the VM, then disable and delete the dry-run keys in IAM.

## GTIC handoff list

GTIC should complete these before go-live.

1. **Firebase project and email links.** Build GTIC's own Firebase project with the [Firebase project setup guide](./firebase-project-setup.md), steps 0 to 14. Open the Google Support case in step 12 (one case per Firebase project) to set the project's email action link target (`notification.sendEmail.callbackUri`) to the DISES Web App's `/auth/action` page, for example `https://<app-web-address>/auth/action`. Without it, Firebase email links open the default Firebase page, which undoes a new authenticator the moment an email scanner opens the link. Your project also sets `DMT_FIREBASE_PROJECT_ID` and the frontend Firebase settings, and Spatial Lab sets the Firebase settings in `tests/support/downloads/service-config.ts`.
2. **Bucket CORS rule for the DISES Web App address.** The browser will fetch signed links directly from `storage.googleapis.com`. CORS only lets that page read the response; the bucket stays private. Save as `cors.json` (replace the origin):

   ```json
   [
     {
       "origin": ["https://<app-web-address>"],
       "method": ["GET", "HEAD"],
       "responseHeader": ["Content-Type", "Content-Length", "Content-Range", "Accept-Ranges", "ETag"],
       "maxAgeSeconds": 3600
     }
   ]
   ```

   ```bash
   gcloud storage buckets update gs://pnn-priorizando-la-naturaleza --cors-file=cors.json
   gcloud storage buckets describe gs://pnn-priorizando-la-naturaleza --format="default(cors_config)"
   ```

3. **Least-privilege keys.** Issue the GCS signer key with only Storage Object Viewer on `pnn-priorizando-la-naturaleza`, as in [Service-account keys](#service-account-keys).
4. **Key rotation with overlap.** Rotate both keys on a schedule and when people leave, following [Rotating a key with overlap](#rotating-a-key-with-overlap). Spatial Lab never holds a key for GTIC's Firebase project.
5. **Uptime alerting.** Choose the monitor and the on-call contact in [Uptime](#uptime).
6. **Release gate before go-live.** Run [Verification](#verification-release-gate) against the GTIC host. Point the DISES Web App at it only after the gate passes.
