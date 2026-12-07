# Base de Datos PostgreSQL — Priorizando la Naturaleza (DISES)

Este directorio contiene la exportación de la base de datos PostgreSQL de la solución:

- `dmt_dises.sql`: respaldo SQL plano portable (compatible con PostgreSQL 14–18).
- `dmt_dises.dump`: respaldo binario en formato custom (`pg_dump -Fc` en PostgreSQL 18.4).
- `001_initial_postgres.sql`: script DDL idempotente utilizado por el migrador automático del backend (`python -m app.db.migrate`).

## Opción 1: Restaurar con Docker Compose (recomendado)

```bash
cd backend
cp .env.example .env
# Configurar POSTGRES_PASSWORD, DATABASE_URL, DMT_GOOGLE_OAUTH_CLIENT_ID,
# DMT_AUTH_JWT_SECRET y DMT_MFA_ENCRYPTION_KEY en backend/.env
docker compose up -d postgres backend
```

El backend aplica `001_initial_postgres.sql` automáticamente al iniciar, o puedes restaurar el dump manualmente:

```bash
docker compose exec -T postgres psql -U dmt_app -d dmt_dises < ../database/dmt_dises.sql
```

## Opción 2: Restaurar en un servidor PostgreSQL existente

```bash
createdb -h 127.0.0.1 -U postgres dmt_dises
psql -h 127.0.0.1 -U postgres -d dmt_dises -f database/dmt_dises.sql
```

O con `pg_restore` (en PostgreSQL 18+):

```bash
pg_restore -h 127.0.0.1 -U postgres -d dmt_dises --no-owner --no-privileges database/dmt_dises.dump
```

## Migración de datos históricos desde Firestore (opcional)

Si deseas cargar los usuarios, solicitudes SIRAP y escenarios previos desde Firestore:

```bash
cd backend
python -m scripts.migrate_firestore_to_postgres --database-url "$DATABASE_URL"
```

> Nota: Al haber migrado la autenticación a FastAPI + PostgreSQL (sin Firebase Auth), los usuarios existentes deberán escanear su código QR TOTP una sola vez en su primer ingreso.
