# Activar el inicio de sesión (PostgreSQL)

[English version](../english/reception/turn-on-sign-in.md)

El código ya está desplegado y funciona sin base de datos: los mapas y las métricas nacionales no la necesitan. El inicio de sesión y los archivos regionales (SIRAP) se activan cuando la API tiene estas cuatro variables. No hay que cambiar código.

## 1. Crear la base de datos

- PostgreSQL 16 o superior (Cloud SQL, o PostgreSQL en GKE con un volumen persistente).
- Base vacía `dmt_dises`, con el usuario `dmt_app` como dueño. No necesita superusuario ni extensiones.
- Accesible desde los pods de la API, con copias de seguridad diarias.

La API crea sus propias tablas al arrancar. No hace falta ejecutar ningún archivo SQL.

## 2. Configurar la API

Defina estas variables en el contenedor de la API. Guarde las tres primeras en un Kubernetes Secret.

| Variable | Valor |
| --- | --- |
| `DATABASE_URL` | `postgresql://dmt_app:CLAVE@HOST:5432/dmt_dises`. Si la clave tiene símbolos como `@`, `/` o `#`, codifíquelos para URL. |
| `DMT_AUTH_JWT_SECRET` | `python -c "import secrets; print(secrets.token_urlsafe(48))"` |
| `DMT_MFA_ENCRYPTION_KEY` | `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"` |
| `DMT_GOOGLE_OAUTH_CLIENT_ID` | `961351909896-3t59j9n1h5ub60l9uqpq619s5ajehnpr.apps.googleusercontent.com` (cliente de UCSB para el sitio de prueba; no es secreto) |

**Guarde una copia segura de `DMT_MFA_ENCRYPTION_KEY` y no la cambie.** Si cambia, todos los autenticadores registrados dejan de funcionar.

Reinicie la API después de definirlas.

## 3. Comprobar

Abra `https://test-priorizandolanaturaleza-api.parquesnacionales.gov.co/auth/status`.

- `"signInReady": true`: la API está lista.
- `missingSettings`: variables que faltan.
- `invalidSettings`: variables con un valor que no funciona. Si aparece `DATABASE_URL`, la API no pudo conectarse o crear sus tablas. El motivo está en los registros del pod.

Esta página muestra nombres de variables, nunca sus valores.

## 4. Nombrar al primer superadministrador

Esa persona inicia sesión una vez en el sitio. Después, ejecute en la base de datos:

```sql
UPDATE users
SET role = 'super-admin', tier = 3, updated_at = now()
WHERE lower(email) = lower('persona@parquesnacionales.gov.co');
```

Debe responder `UPDATE 1`. Las demás solicitudes de acceso se aprueban desde la aplicación.

## Usar un cliente de Google de Parques (opcional)

1. Cree un cliente OAuth de tipo web, con la pantalla de consentimiento en **Externo**.
2. Agregue `https://test-priorizandolanaturaleza.parquesnacionales.gov.co` a los orígenes autorizados de JavaScript.
3. Ponga el mismo ID en `DMT_GOOGLE_OAUTH_CLIENT_ID` (API) y en `GOOGLE_CLIENT_ID` al compilar el frontend.
