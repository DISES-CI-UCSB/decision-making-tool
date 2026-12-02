[← Volver a la descripción general de la entrega técnica](./README.md)

# Guía de configuración del proyecto de Firebase para GTIC

> **Estado: derivado de los scripts de `frontend/scripts/firebase-setup/`.** Spatial Lab ensayó los pasos 0 a 4 y 6 a 11 y 14 sobre un proyecto nuevo de prueba, y todas las pruebas de versión que dependen de Firebase pasaron contra él. El paso 5 (proveedor de Google), el 12 (soporte de Google) y el 13 (requiere a una persona) no se han ensayado de extremo a extremo. Esta guía reemplaza la antigua «Lista de verificación de transferencia del proyecto Firebase»: GTIC construye su propio proyecto en lugar de asumir el de Spatial Lab. La versión en inglés es [`english/reception/firebase-project-setup.md`](../english/reception/firebase-project-setup.md); si hay diferencias, prevalece la versión en inglés.

Esta página es autónoma. Las demás páginas enlazan aquí en lugar de repetirla.

## 1. Descripción general

GTIC (Grupo de Tecnologías de Información y Comunicaciones, el equipo de TI de Parques Nacionales) construye su propio proyecto de Firebase. Firebase es la plataforma de aplicaciones de Google, y un proyecto es un conjunto cerrado de configuraciones, usuarios y datos. El proyecto de GTIC copia la configuración del proyecto de Spatial Lab, `dises-decision-making-tool`:

- **Inicio de sesión con Google** únicamente, más un segundo paso con una aplicación autenticadora (TOTP, contraseña de un solo uso basada en el tiempo: el código de 6 dígitos que genera una aplicación autenticadora).
- **Firestore** (la base de datos de documentos de Firebase) con las reglas de seguridad de este repositorio.
- **Una cuenta de servicio** (una identidad de robot) para la Metrics API.
- **Un destino para los enlaces de los correos** que solo el soporte de Google puede configurar.

Nada pasa del proyecto de Spatial Lab y no se importa ninguna cuenta. Todas las personas inician sesión de nuevo y configuran de nuevo su autenticador. Los escenarios guardados permanecen en el proyecto de Spatial Lab. GTIC es dueño del proyecto nuevo desde el comienzo.

GTIC le devuelve a Spatial Lab dos cosas: el **ID del proyecto** y la **configuración web pública** (siete valores; consulte el [paso 8](#paso-8-registrar-la-aplicación-web-script)). No son secretos. GTIC nunca envía claves, archivos de claves, tokens ni enlaces firmados, ni en tickets, ni en el chat, ni por correo.

## 2. Antes de empezar

**Roles.** La persona que ejecuta la configuración necesita:

- **Owner** (propietario) del proyecto nuevo. Owner es el rol más alto en IAM (Identity and Access Management, la administración de identidades y accesos de Google Cloud). Cubre todos los permisos que usan los scripts.
- **Billing Account User** (`roles/billing.user`) en la cuenta de facturación, para vincularla en el paso 2.
- Permiso para crear una clave de cuenta de servicio. Si la organización de GTIC bloquea las claves (política `iam.disableServiceAccountKeyCreation` o `iam.managed.disableServiceAccountKeyCreation`), GTIC necesita una excepción para las cuentas de servicio de los pasos 11 y 14. El paso 0 lo informa.

**Facturación.** La facturación debe estar activa, en el plan Blaze (pago por uso). La actualización a Identity Platform, que necesita el paso del autenticador, solo se ejecuta desde la API en un proyecto con facturación. El nivel gratuito cubre 50.000 usuarios activos mensuales.

**Herramientas.**

- Node 22 o superior.
- `gcloud` (la herramienta de línea de comandos de Google Cloud), con sesión iniciada como Owner: `gcloud auth login`.
- Una copia de trabajo de la carpeta `frontend`. Los scripts de configuración usan solo los módulos incorporados de Node, así que no necesitan `yarn install`. Los dos atajos de `yarn` de esta guía (`yarn firebase-setup:verify` y `yarn test:firestore-rules`) requieren Yarn; los comandos `node` que aparecen junto a ellos no.

**Quién hace qué.**

| Tarea | GTIC | Spatial Lab |
| --- | --- | --- |
| Crear el proyecto, la facturación, los Owners y la ubicación de Firestore | Sí, todas son decisiones propias de GTIC | No necesita nada |
| Pasos de la consola 1 y 5 | Sí | Asesora |
| Ejecutar los scripts de configuración | Sí | Los escribe |
| Caso de soporte de Google | Sí (requiere ser Owner del proyecto) | Suministra el texto |
| Clave de cuenta de servicio, montada en la API | Sí (el operador del servidor de GTIC monta las claves) | Nunca la ve |
| Definir las variables de la compilación de prueba y publicar la rama `test` | Ejecuta el pipeline | Define los valores |
| Primer super-admin | Inicia sesión; un Owner ejecuta el paso 13 | Asesora |
| Pruebas de versión | Entrega la clave de administrador exclusiva para pruebas a quien prueba | Las ejecuta |

## 3. Configuración paso a paso

Cada paso indica dónde se realiza: **Consola** (el sitio web de Firebase o de Google Cloud), **Script** o **Soporte de Google**. Todos los scripts están en `frontend/scripts/firebase-setup/`. Ejecute cada uno desde `frontend/` como `node scripts/firebase-setup/<script> --project <id> ...`; los nombres cortos de abajo omiten ese prefijo. Cada uno:

- necesita `--project <id>`; nada tiene un proyecto predeterminado,
- verifica primero y no cambia nada cuando la configuración ya es correcta, de modo que es seguro ejecutarlo de nuevo,
- acepta `--dry-run` para solo informar y `--help` para ver sus opciones,
- nunca imprime claves ni tokens.

En los comandos siguientes, `<id>` es el ID del proyecto de GTIC.

### Paso 0. Verificar los requisitos previos (Script, solo lectura)

```bash
node scripts/firebase-setup/00-check-prerequisites.mjs --project <id>
```

Cree primero el proyecto (paso 1). El script lee los permisos del proyecto, así que no puede ejecutarse antes de que exista.

**Verificación:** la primera línea dice «✓ Step 0. Prerequisites». La línea de facturación dice «not enabled yet» hasta el paso 2.

### Paso 1. Crear el proyecto (Consola)

GTIC elige el proyecto de Google Cloud, el nombre y el ID del proyecto, dónde queda dentro de la organización de GTIC y quiénes son los Owners. Spatial Lab no necesita saber nada de esto. El ID no se puede cambiar después.

Si GTIC creó el proyecto en Google Cloud y no en la consola de Firebase, agréguele Firebase:

```bash
node scripts/firebase-setup/01-add-firebase.mjs --project <id>
```

**Verificación:** el script informa «Firebase is added».

### Paso 2. Asociar la facturación (Consola o Script)

Vincule una cuenta de facturación de GTIC. `gcloud billing accounts list` muestra los ID; use una cuya columna OPEN sea True, porque una cuenta cerrada se vincula sin error pero deja la facturación apagada.

```bash
node scripts/firebase-setup/02-link-billing.mjs --project <id> --billing-account <ACCOUNT_ID>
```

**Verificación:** «Billing is enabled».

### Paso 3. Activar las API (Script)

```bash
node scripts/firebase-setup/03-enable-apis.mjs --project <id>
```

Activa Cloud Resource Manager, Firebase Management, Firebase Hosting, Firebase Rules, Cloud Firestore, IAM, Identity Toolkit, Security Token y Service Usage. Nunca desactiva nada.

**Verificación:** «All 9 required APIs are enabled».

### Paso 4. Actualizar Authentication a Identity Platform (Script)

```bash
node scripts/firebase-setup/04-upgrade-identity-platform.mjs --project <id>
```

Sin facturación falla con `HTTP 400 BILLING_NOT_ENABLED`. Mientras este paso no pase, Authentication no existe, así que los pasos 5, 6, 7, 12 y 13 se detienen con «step 4 not done».

**Verificación:** «Authentication subtype is IDENTITY_PLATFORM».

### Paso 5. Activar el inicio de sesión con Google (Consola y luego Script)

En la consola de Firebase: Authentication, Sign-in method, Add new provider, Google, Enable. Elija un correo de soporte y luego Save. Debe hacerse en la consola porque esta crea por usted el cliente web de OAuth (la identidad de inicio de sesión con Google de la aplicación).

**Si el proyecto está dentro de una organización de Google Workspace, revise el tipo de usuario de la pantalla de consentimiento de OAuth en Google Cloud (Google Auth Platform, Audience). Debe ser External.** Con Internal, solo pueden iniciar sesión las cuentas del dominio de GTIC.

Luego defina el proveedor de correo y contraseña (Email/Password): `on` en un proyecto de **prueba**, `off` en producción.

```bash
node scripts/firebase-setup/05-google-sign-in.mjs --project <id> --password-sign-in on
```

Las pruebas de versión de Spatial Lab inician sesión con usuarios desechables mediante contraseña, así que un proyecto de prueba lo necesita activo. Con el proveedor apagado, un inicio de sesión con contraseña falla con `auth/operation-not-allowed`. En ambos casos, las reglas de Firestore rechazan un primer registro de usuario que no provenga de Google.

**Verificación:** «Google provider is enabled» y el estado de Email/Password que usted pidió.

### Paso 6. Activar TOTP con 5 intervalos adyacentes (Script)

```bash
node scripts/firebase-setup/06-enable-totp.mjs --project <id>
```

Un intervalo adyacente es una ventana vecina de 30 segundos que el servidor también acepta. El script deja toda la lista de segundos factores solo con TOTP, de modo que los códigos por SMS quedan apagados.

**Verificación:** «TOTP enabled, adjacent intervals 5» y «SMS second factor off».

### Paso 7. Definir los dominios autorizados (Script)

```bash
node scripts/firebase-setup/07-authorized-domains.mjs --project <id> \
  --domain test-priorizandolanaturaleza.parquesnacionales.gov.co --domain localhost
```

La aplicación inicia sesión con una ventana emergente (`signInWithPopup`), así que debe figurar cada host que abra esa ventana. El script también agrega los dominios propios del proyecto, `<site>.firebaseapp.com` y `<site>.web.app`, que sirven las páginas auxiliares del inicio de sesión. Esos dos existen solo después de que el paso 8 crea el sitio de Hosting predeterminado, por lo que **debe ejecutar este paso de nuevo después del paso 8**.

Los proyectos creados después del 28 de abril de 2025 ya no incluyen `localhost` de forma predeterminada; déjelo fuera de producción. El host de producción se agrega más adelante de la misma forma. El script solo agrega; nunca quita un dominio.

El sitio de prueba de GTIC hoy no envía el encabezado `Cross-Origin-Opener-Policy` (verificado el 1 de diciembre de 2026), así que las ventanas emergentes funcionan. Si la puerta de enlace de GTIC llegara a agregarlo, debe ser `same-origin-allow-popups`.

**Verificación:** ninguna línea «Missing».

### Paso 8. Registrar la aplicación web (Script)

```bash
node scripts/firebase-setup/08-register-web-app.mjs --project <id>
```

Desde el 15 de octubre de 2026, Firebase crea el sitio de Hosting predeterminado de un proyecto solo cuando se pide. Su host `firebaseapp.com` pasa a ser el `authDomain` de la aplicación web, así que el script primero se asegura de que ese sitio exista y luego registra una aplicación web llamada `dises-web-app`.

Escribe los siete valores de compilación en `frontend/.env.firebase-web-config.local` (ignorado por git): `FIREBASE_API_KEY`, `FIREBASE_AUTH_DOMAIN`, `FIREBASE_PROJECT_ID`, `FIREBASE_STORAGE_BUCKET`, `FIREBASE_MESSAGING_SENDER_ID`, `FIREBASE_APP_ID` y `FIREBASE_MEASUREMENT_ID`. `FIREBASE_STORAGE_BUCKET` y `FIREBASE_MEASUREMENT_ID` pueden quedar vacíos: la aplicación no usa Cloud Storage for Firebase ni Analytics. `GOOGLE_CLIENT_ID` queda vacío. Envíe los valores de ese archivo a Spatial Lab.

Ahora ejecute de nuevo el paso 7 para que se autoricen los dos hosts del sitio nuevo.

**Verificación:** los cinco valores obligatorios están completos.

### Paso 9. Crear Firestore (Script)

```bash
node scripts/firebase-setup/09-create-firestore.mjs --project <id> --location <ubicación>
```

Modo nativo, con protección contra eliminación activada. GTIC elige la ubicación, por ejemplo `southamerica-east1`. No se puede cambiar después de la creación.

**Verificación:** «(default) database: FIRESTORE_NATIVE».

### Paso 10. Desplegar las reglas de seguridad (Script)

```bash
node scripts/firebase-setup/10-deploy-firestore-rules.mjs --project <id>
```

Publica `frontend/firestore.rules` mediante la API de Firebase Rules, por lo que siempre nombra su proyecto. No use un `firebase deploy` simple aquí: `frontend/.firebaserc` usa por defecto `co-parquesnacionales-cld-01a`, el proyecto de alojamiento ya existente de GTIC. No hay índices compuestos, Cloud Functions ni reglas de Storage que copiar. Para probar primero el archivo del repositorio de forma local, ejecute `yarn test:firestore-rules` desde `frontend/`.

**Verificación:** «Published rules equal the repo file».

### Paso 11. Crear la cuenta de servicio de la Metrics API (Script)

```bash
node scripts/firebase-setup/11-metrics-api-service-account.mjs --project <id> \
  --key-out <ruta en el punto de montaje de secretos del servidor de la API>
```

Crea `dmt-metrics-api-firebase` con exactamente dos roles: `roles/firebaseauth.admin` (Firebase Authentication Admin) y `roles/datastore.user` (Cloud Datastore User). Con `--key-out` escribe allí un único archivo de clave, legible solo por su propietario. Nunca quita roles; se detiene y nombra cualquier rol adicional para que una persona lo quite.

Monte la clave en modo de solo lectura, defina `DMT_FIREBASE_SERVICE_ACCOUNT_FILE` con su ruta y defina `DMT_FIREBASE_PROJECT_ID=<id>`. No use la cuenta predeterminada del Firebase Admin SDK. La [guía operativa de la VM de la Metrics API](../english/reception/metrics-api-vm-runbook.md#service-account-keys) (disponible solo en inglés) cubre el montaje y la rotación.

**Verificación:** «Roles are exactly» con ambos roles; una solicitud de descargas no devuelve 503 `session_check_failed`.

### Paso 12. Enlace de acción de los correos (Soporte de Google)

Solo Google puede definir `notification.sendEmail.callbackUri`. La consola y la API responden HTTP 400 `EMAIL_TEMPLATE_UPDATE_NOT_ALLOWED`; ni Blaze, ni los dominios de correo personalizados, ni los dominios autorizados levantan esa restricción.

```bash
node scripts/firebase-setup/12-email-action-link.mjs --project <id> \
  --site https://test-priorizandolanaturaleza.parquesnacionales.gov.co --case-text
```

El script muestra el valor actual e imprime el [texto del caso de soporte](#5-texto-del-caso-de-soporte-español) con el ID y el número del proyecto ya completados (el script imprime la versión en inglés; la versión en español está en la sección 5 de esta página). Presente el caso en [firebase.google.com/support](https://firebase.google.com/support) (Contact us, Authentication, email templates). El soporte de Firebase es gratuito en todos los planes. Otras personas reportan una respuesta en pocos días hábiles, y cada cambio posterior exige una solicitud nueva.

**Verificación:** el script informa «Matches the site /auth/action page», y un autenticador configurado en un buzón protegido por un escáner de correo sobrevive al cierre de sesión.

### Paso 13. Primer super-admin (Script, después de que la persona inicie sesión)

La persona inicia sesión una vez con Google y configura un autenticador. Eso crea su registro `users/{uid}`. Luego un Owner del proyecto ejecuta:

```bash
node scripts/firebase-setup/13-bootstrap-super-admin.mjs --project <id> --email <persona>
```

Define `role: super-admin`, `tier: 3`, `status: active`. Se niega a continuar si la persona no ha iniciado sesión o aún no tiene un autenticador. La persona cierra sesión y vuelve a iniciarla con un código.

**Verificación:** se abre la consola de administración.

### Paso 14. Clave de administrador exclusiva para pruebas (Script, solo proyectos de prueba)

```bash
node scripts/firebase-setup/14-release-tests-service-account.mjs --project <id> \
  --key-out <ruta en el computador de quien prueba>
```

Crea `dmt-release-tests-admin` con los mismos dos roles del paso 11. Son el mínimo: las pruebas de versión crean, actualizan, cierran sesión y eliminan usuarios desechables (Authentication) y escriben y eliminan sus registros (Firestore). Quien prueba define `DMT_TEST_FIREBASE_ADMIN_KEY_FILE` con la ruta. Mantenga esta clave únicamente en el computador de quien prueba. Consulte [Qué hace la clave de administrador exclusiva para pruebas](#qué-hace-la-clave-de-administrador-exclusiva-para-pruebas).

### Verificar todo de una vez

```bash
yarn firebase-setup:verify --project <id> --kind test \
  --site https://test-priorizandolanaturaleza.parquesnacionales.gov.co \
  --domain localhost --super-admin <persona>
```

Sin Yarn, ejecute `node scripts/firebase-setup/verify-firebase-config.mjs` con las mismas opciones. Es de solo lectura e imprime aprobado o fallido por cada paso. Use `--kind production` para un proyecto de producción.

## 4. Guía operativa del cambio de proyecto

| # | Paso | Responsable | Cómo sabemos que funcionó |
| --- | --- | --- | --- |
| 1 | Crear el proyecto siguiendo esta guía | GTIC | `yarn firebase-setup:verify` aprueba todos los pasos excepto el 12 y el 13 |
| 2 | Presentar el caso de soporte de Google | GTIC | El paso 12 coincide; un autenticador sobrevive al cierre de sesión en un buzón con escáner |
| 3 | Enviar el ID del proyecto y la configuración web; montar la clave nueva; definir `DMT_FIREBASE_PROJECT_ID` en la API | GTIC | La API arranca; una llamada de descargas con un token del proyecto nuevo es aceptada |
| 4 | Definir las variables de Firebase de la compilación de prueba; publicar la rama `test` del frontend en Gitea | Spatial Lab | El sitio compilado contiene el ID del proyecto nuevo y ninguno de los de Spatial Lab |
| 5 | El primer super-admin inicia sesión y se le asigna el rol | Owner de GTIC, junto con la persona | La consola de administración se abre después de iniciar sesión con un código |
| 6 | Ejecutar las pruebas de autenticación contra el sitio y la API de GTIC | Spatial Lab | La compuerta de versión se aprueba |
| 7 | Quitar la clave de Firebase de Spatial Lab de la API de GTIC | GTIC, confirmado por Spatial Lab | Una búsqueda en el despliegue no encuentra `dises-decision-making-tool` |

**Notas de secuencia.**

- Haga el paso 2 y espere la respuesta de Google antes del paso 5. Si las personas se inscriben primero, los escáneres pueden quitar todos sus autenticadores a la vez.
- Los pasos 3 y 4 deben hacerse cerca uno del otro. Una vez que la API verifica los tokens contra el proyecto nuevo, los tokens del proyecto de Spatial Lab fallan hasta que se vuelva a compilar el sitio.

## 5. Texto del caso de soporte (español)

Use este texto si GTIC prefiere presentar el caso en español. El script `12-email-action-link.mjs --case-text` imprime la versión en inglés ya completada; la versión en inglés está en la [guía en inglés](../english/reception/firebase-project-setup.md#5-support-case-text-english).

**Asunto:** Solicitud para configurar el enlace de acción de los correos (`notification.sendEmail.callbackUri`) en el proyecto `<ID DEL PROYECTO DE GTIC>`

```text
Buen día,

Operamos el proyecto de Firebase <ID DEL PROYECTO DE GTIC> (número de
proyecto <NÚMERO>) para Parques Nacionales Naturales de Colombia. La
facturación está activa y Authentication está actualizado a Identity
Platform.

Les solicitamos configurar notification.sendEmail.callbackUri en este
proyecto con el valor:

  https://test-priorizandolanaturaleza.parquesnacionales.gov.co/auth/action

Motivo: nuestra aplicación usa autenticación multifactor TOTP. Firebase
envía a cada persona un correo de «agregó la verificación en dos pasos» con
un enlace para deshacer el cambio. Los escáneres de seguridad del correo de
nuestra organización abren ese enlace de forma automática en pocos segundos.
La página predeterminada de Firebase aplica la reversión en el instante en
que carga, de modo que el autenticador de la persona se elimina antes de que
vea el correo. Nuestra página en /auth/action pide un clic en un botón de
confirmación, por lo que un escáner no puede deshacer nada.

Lo que intentamos: definir este valor en la consola de Firebase y mediante
la API de Identity Toolkit. Ambos devuelven HTTP 400
EMAIL_TEMPLATE_UPDATE_NOT_ALLOWED.

Les pedimos también que nos informen si esta restricción puede levantarse
para que podamos cambiar el valor por nuestra cuenta más adelante, por
ejemplo cuando el host de producción esté listo.

Gracias.
<NOMBRE>, Owner del proyecto, <CORREO DE GTIC>
```

**Un caso por proyecto de Firebase.** El destino del enlace de los correos es un único valor en cada proyecto, y Google aplica cada cambio como una solicitud independiente. Si GTIC crea proyectos separados para pruebas y producción, cada uno necesita su propio caso, con el `/auth/action` de su propio sitio. Si comparten un proyecto, un solo caso lo cubre, y todos los correos enlazan a ese único sitio. La estructura de proyectos de GTIC decide cuál aplica.

## 6. Scripts de configuración

Todos están en `frontend/scripts/firebase-setup/`, reciben `--project`, admiten `--dry-run`, son seguros de repetir y nunca imprimen claves ni tokens.

| Script | Paso | Qué hace | ¿Cambia algo? |
| --- | --- | --- | --- |
| `00-check-prerequisites.mjs` | 0 | Node, gcloud, sesión iniciada, permisos de Owner, facturación, política de claves | No |
| `01-add-firebase.mjs` | 1 | Agrega Firebase a un proyecto de Google Cloud existente | Solo si falta |
| `02-link-billing.mjs` | 2 | Vincula la cuenta de facturación que usted indica | Solo con `--billing-account` |
| `03-enable-apis.mjs` | 3 | Activa las 9 API | Solo las que faltan |
| `04-upgrade-identity-platform.mjs` | 4 | Actualización a Identity Platform | Solo si no está actualizado |
| `05-google-sign-in.mjs` | 5 | Verifica el inicio de sesión con Google; activa o desactiva Email/Password | Solo Email/Password |
| `06-enable-totp.mjs` | 6 | TOTP activo, 5 intervalos, SMS apagado | Solo si es distinto |
| `07-authorized-domains.mjs` | 7 | Agrega los hosts indicados y los hosts de inicio de sesión del proyecto | Solo agrega |
| `08-register-web-app.mjs` | 8 | Sitio de Hosting predeterminado, una aplicación web, escribe el archivo de valores de compilación | Solo si falta |
| `09-create-firestore.mjs` | 9 | Base de datos en modo nativo con protección contra eliminación | Solo si falta |
| `10-deploy-firestore-rules.mjs` | 10 | Publica `firestore.rules` | Solo si es distinto |
| `11-metrics-api-service-account.mjs` | 11 | Cuenta, dos roles, clave opcional | Solo agrega |
| `12-email-action-link.mjs` | 12 | Muestra el enlace de acción; imprime el texto del caso | No |
| `13-bootstrap-super-admin.mjs` | 13 | Define rol, nivel y estado en un registro existente | Solo si es distinto |
| `14-release-tests-service-account.mjs` | 14 | Cuenta exclusiva para pruebas, dos roles, clave opcional | Solo agrega |
| `verify-firebase-config.mjs` (`yarn firebase-setup:verify`) | todos | Aprobado o fallido por paso | No |

Los scripts de administración anteriores siguen vigentes una vez que el proyecto existe. Ahora exigen `FIREBASE_PROJECT_ID` y no tienen valor predeterminado: `enable-totp-mfa.mjs` (equivale al paso 6), `reset-totp-mfa.mjs` (quita el autenticador de una persona y cierra sus sesiones) y `backfill-user-directory.mjs` (no se necesita en un proyecto nuevo).

### Qué hace la clave de administrador exclusiva para pruebas

Las pruebas de versión (`test-accounts.ts`) la usan con el Admin SDK (la biblioteca de Firebase del lado del servidor, de Google) para crear usuarios desechables con direcciones `dmt-test-<hex>@dmt-test.invalid`. Las direcciones terminan en `.invalid`, así que no existe ningún buzón real. Las pruebas escriben sus registros `users/{uid}` y lo eliminan todo al terminar. Luego inician sesión con el correo y la contraseña de cada cuenta mediante la biblioteca cliente normal. Esta clave nunca va en un servidor.

## 7. Decisiones ya tomadas

- **Todas las personas se inscriben de nuevo.** No se importa ninguna cuenta.
- **GTIC es dueño del proyecto desde el comienzo.** GTIC presenta el caso de soporte y administra el proyecto después. Spatial Lab entrega esta guía y los scripts.
- **Proveedor Email/Password:** activo en un proyecto de prueba, apagado en producción (paso 5).
- **Caso de soporte de producción:** un caso por proyecto de Firebase (sección 5).

Decisiones propias de GTIC, que Spatial Lab no necesita conocer: qué proyecto y qué organización de Google Cloud, quiénes son los Owners del proyecto, dónde se ubica Firestore, la cuenta de facturación y si pruebas y producción usan proyectos de Firebase separados.
