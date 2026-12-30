# Turn on sign-in (PostgreSQL)

[Versión en español](../../spanish/activar-inicio-de-sesion.md)

The deployed code runs without a database: national maps and metrics do not need one. Sign-in and regional (SIRAP) files turn on once the API has these four settings. No code change is needed.

## 1. Create the database

- PostgreSQL 16 or later (Cloud SQL, or PostgreSQL in GKE with a persistent volume).
- An empty database `dmt_dises`, owned by the user `dmt_app`. No superuser or extensions.
- Reachable from the API pods, with daily backups.

The API creates its own tables when it starts. There is no SQL file to run.

## 2. Configure the API

Set these on the API container. Keep the first three in a Kubernetes Secret.

| Setting | Value |
| --- | --- |
| `DATABASE_URL` | `postgresql://dmt_app:PASSWORD@HOST:5432/dmt_dises`. URL-encode symbols such as `@`, `/` or `#` in the password. |
| `DMT_AUTH_JWT_SECRET` | `python -c "import secrets; print(secrets.token_urlsafe(48))"` |
| `DMT_MFA_ENCRYPTION_KEY` | `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"` |
| `DMT_GOOGLE_OAUTH_CLIENT_ID` | `961351909896-3t59j9n1h5ub60l9uqpq619s5ajehnpr.apps.googleusercontent.com` (UCSB's client for the test site; not a secret) |

**Keep a safe copy of `DMT_MFA_ENCRYPTION_KEY` and never change it.** If it changes, every registered authenticator stops working.

Restart the API after setting them.

## 3. Check it

Open `https://test-priorizandolanaturaleza-api.parquesnacionales.gov.co/auth/status`.

- `"signInReady": true`: the API is ready.
- `missingSettings`: settings that are not there.
- `invalidSettings`: settings whose value does not work. If `DATABASE_URL` is listed, the API could not connect or create its tables. The pod logs give the reason.

This page shows setting names, never values.

## 4. Name the first super admin

That person signs in once on the site. Then run this on the database:

```sql
UPDATE users
SET role = 'super-admin', tier = 3, updated_at = now()
WHERE lower(email) = lower('person@parquesnacionales.gov.co');
```

It should answer `UPDATE 1`. Other access requests are approved in the app.

## Use a Parques Google client (optional)

1. Create a web OAuth client, with the consent screen set to **External**.
2. Add `https://test-priorizandolanaturaleza.parquesnacionales.gov.co` to its authorized JavaScript origins.
3. Put the same ID in `DMT_GOOGLE_OAUTH_CLIENT_ID` (API) and in `GOOGLE_CLIENT_ID` when building the frontend.
