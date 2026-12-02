# Comandos de configuración de Firebase

Ejecútelos en orden, desde la carpeta `frontend/`. Las explicaciones completas están en la guía de configuración del repositorio backend: `docs/handoffs/parques-it/spanish/firebase-project-setup.md`. Versión en inglés de esta página: [README_EN.md](./README_EN.md).

Cada script verifica primero y no cambia nada si la configuración ya es correcta, así que puede ejecutar cualquiera de ellos de nuevo. Agregue `--dry-run` para ver qué cambiaría un script sin cambiar nada. Ningún script imprime claves.

## Antes de empezar

```bash
gcloud auth login
cd frontend
export PROJECT_ID=<id-de-su-proyecto-de-firebase>
```

Cree primero usted mismo el proyecto de Google Cloud (consola de Firebase, Add project). Se necesita Node 22 o superior y `gcloud`.

## Comandos

```bash
# 0. Verificar herramientas y permisos
node scripts/firebase-setup/00-check-prerequisites.mjs --project $PROJECT_ID

# 1. Solo si creó el proyecto en Google Cloud y no en la consola de Firebase
node scripts/firebase-setup/01-add-firebase.mjs --project $PROJECT_ID

# 2. Vincular una cuenta de facturación abierta (gcloud billing accounts list muestra OPEN = True)
node scripts/firebase-setup/02-link-billing.mjs --project $PROJECT_ID --billing-account <ID_CUENTA_DE_FACTURACION>

# 3. Activar las API de Google
node scripts/firebase-setup/03-enable-apis.mjs --project $PROJECT_ID

# 4. Actualizar Authentication a Identity Platform
node scripts/firebase-setup/04-upgrade-identity-platform.mjs --project $PROJECT_ID
```

**El paso 5 empieza en la consola.** Abra la consola de Firebase, Authentication, Sign-in method, Add new provider, Google, Enable, elija un correo de soporte, Save. Luego:

```bash
# 5. Email/Password: "on" en un proyecto de prueba, "off" en producción
node scripts/firebase-setup/05-google-sign-in.mjs --project $PROJECT_ID --password-sign-in on

# 6. Segundo paso con aplicación autenticadora (TOTP)
node scripts/firebase-setup/06-enable-totp.mjs --project $PROJECT_ID

# 7. Dominios autorizados (primera ejecución)
node scripts/firebase-setup/07-authorized-domains.mjs --project $PROJECT_ID \
  --domain test-priorizandolanaturaleza.parquesnacionales.gov.co --domain localhost

# 8. Registrar la aplicación web. Escribe .env.firebase-web-config.local. Envíenos sus valores.
node scripts/firebase-setup/08-register-web-app.mjs --project $PROJECT_ID

# 7 de nuevo. El paso 8 crea dos hosts más que deben quedar autorizados.
node scripts/firebase-setup/07-authorized-domains.mjs --project $PROJECT_ID \
  --domain test-priorizandolanaturaleza.parquesnacionales.gov.co --domain localhost

# 9. Crear Firestore. Usted elige la ubicación. No se puede cambiar después.
node scripts/firebase-setup/09-create-firestore.mjs --project $PROJECT_ID --location southamerica-east1

# 10. Publicar las reglas de seguridad de Firestore
node scripts/firebase-setup/10-deploy-firestore-rules.mjs --project $PROJECT_ID

# 11. Crear la cuenta de servicio de la Metrics API y su archivo de clave.
#     Escriba la clave directamente en la carpeta de secretos del servidor de la API. No se la envíe a nadie.
node scripts/firebase-setup/11-metrics-api-service-account.mjs --project $PROJECT_ID \
  --key-out <ruta en el punto de montaje de secretos del servidor de la API>

# 12. Mostrar el enlace de acción de los correos e imprimir el texto del caso de soporte de Google
node scripts/firebase-setup/12-email-action-link.mjs --project $PROJECT_ID \
  --site https://test-priorizandolanaturaleza.parquesnacionales.gov.co --case-text
```

El paso 12 solo imprime el texto (en inglés; la versión en español está en la guía). Usted presenta el caso ante el soporte de Google y espera la respuesta antes de que la primera persona inicie sesión.

## Después de que la primera persona inicie sesión

```bash
# 13. Asignarle el rol de primer super-admin (lo ejecuta un Owner del proyecto)
node scripts/firebase-setup/13-bootstrap-super-admin.mjs --project $PROJECT_ID --email <persona@dominio>
```

## Solo proyectos de prueba

```bash
# 14. Archivo de clave para las pruebas de versión. Déjelo en el computador de quien prueba, nunca en un servidor.
node scripts/firebase-setup/14-release-tests-service-account.mjs --project $PROJECT_ID \
  --key-out <ruta en el computador de quien prueba>
```

## Verificar todo de una vez

```bash
node scripts/firebase-setup/verify-firebase-config.mjs --project $PROJECT_ID --kind test \
  --site https://test-priorizandolanaturaleza.parquesnacionales.gov.co --domain localhost \
  --super-admin <persona@dominio>
```

Use `--kind production` para un proyecto de producción. Solo lee e imprime aprobado o fallido por cada paso.

## Qué enviarle a Spatial Lab

Solo el ID del proyecto y los valores de la configuración web del paso 8. No son secretos. Nunca envíe claves, archivos de claves ni tokens.
