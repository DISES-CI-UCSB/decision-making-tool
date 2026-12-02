# Firebase setup commands

Run these in order, from the `frontend/` folder. Full explanations are in the setup guide in the backend repository: `docs/handoffs/parques-it/english/reception/firebase-project-setup.md`. Spanish version of this page (the default on Gitea): [README.md](./README.md).

Every script checks first and changes nothing if the setting is already right, so you can run any of them again. Add `--dry-run` to see what a script would change without changing it. No script prints keys.

## Before you start

```bash
gcloud auth login
cd frontend
export PROJECT_ID=<your-firebase-project-id>
```

Create the Google Cloud project yourself first (Firebase Console, Add project). Node 22 or newer and `gcloud` are required.

## Commands

```bash
# 0. Check your tools and permissions
node scripts/firebase-setup/00-check-prerequisites.mjs --project $PROJECT_ID

# 1. Only if you created the project in Google Cloud and not in the Firebase Console
node scripts/firebase-setup/01-add-firebase.mjs --project $PROJECT_ID

# 2. Link a billing account that is open (gcloud billing accounts list shows OPEN = True)
node scripts/firebase-setup/02-link-billing.mjs --project $PROJECT_ID --billing-account <BILLING_ACCOUNT_ID>

# 3. Turn on the Google APIs
node scripts/firebase-setup/03-enable-apis.mjs --project $PROJECT_ID

# 4. Upgrade Authentication to Identity Platform
node scripts/firebase-setup/04-upgrade-identity-platform.mjs --project $PROJECT_ID
```

**Step 5 starts in the Console.** Open Firebase Console, Authentication, Sign-in method, Add new provider, Google, Enable, pick a support email, Save. Then:

```bash
# 5. Email/Password: "on" for a test project, "off" for production
node scripts/firebase-setup/05-google-sign-in.mjs --project $PROJECT_ID --password-sign-in on

# 6. Authenticator-app second step (TOTP)
node scripts/firebase-setup/06-enable-totp.mjs --project $PROJECT_ID

# 7. Authorized domains (first run)
node scripts/firebase-setup/07-authorized-domains.mjs --project $PROJECT_ID \
  --domain test-priorizandolanaturaleza.parquesnacionales.gov.co --domain localhost

# 8. Register the web app. Writes .env.firebase-web-config.local. Send us its values.
node scripts/firebase-setup/08-register-web-app.mjs --project $PROJECT_ID

# 7 again. Step 8 creates two more hosts that must be authorized.
node scripts/firebase-setup/07-authorized-domains.mjs --project $PROJECT_ID \
  --domain test-priorizandolanaturaleza.parquesnacionales.gov.co --domain localhost

# 9. Create Firestore. You choose the location. It cannot change later.
node scripts/firebase-setup/09-create-firestore.mjs --project $PROJECT_ID --location southamerica-east1

# 10. Publish the Firestore security rules
node scripts/firebase-setup/10-deploy-firestore-rules.mjs --project $PROJECT_ID

# 11. Create the Metrics API service account and its key file.
#     Write the key straight to the API server's secret folder. Never send it to anyone.
node scripts/firebase-setup/11-metrics-api-service-account.mjs --project $PROJECT_ID \
  --key-out <path on the API server's secret mount>

# 12. Show the email action link and print the Google Support case text
node scripts/firebase-setup/12-email-action-link.mjs --project $PROJECT_ID \
  --site https://test-priorizandolanaturaleza.parquesnacionales.gov.co --case-text
```

Step 12 only prints the text. You send the case to Google Support yourself, and you wait for the reply before the first person signs in.

## After the first person signs in

```bash
# 13. Make them the first super-admin (a project Owner runs this)
node scripts/firebase-setup/13-bootstrap-super-admin.mjs --project $PROJECT_ID --email <person@domain>
```

## Test projects only

```bash
# 14. Key file for the release tests. Keep it on the tester's computer, never on a server.
node scripts/firebase-setup/14-release-tests-service-account.mjs --project $PROJECT_ID \
  --key-out <path on the tester's computer>
```

## Check everything at once

```bash
node scripts/firebase-setup/verify-firebase-config.mjs --project $PROJECT_ID --kind test \
  --site https://test-priorizandolanaturaleza.parquesnacionales.gov.co --domain localhost \
  --super-admin <person@domain>
```

Use `--kind production` for a production project. It only reads and prints pass or fail for each step.

## What to send back to Spatial Lab

Only the project ID and the web config values from step 8. They are not secrets. Never send keys, key files, or tokens.
