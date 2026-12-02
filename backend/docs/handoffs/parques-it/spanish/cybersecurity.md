[← Volver a la descripción general de la entrega técnica](./README.md)

# Ciberseguridad y protección de datos

> **Estado: derivado del repositorio y verificado con el código fuente actual.** La política de producción, la responsabilidad sobre la infraestructura y los requisitos institucionales de seguridad de Colombia aún requieren decisiones de TI de Parques; consulte [Decisiones de seguridad solicitadas a TI de Parques](#security-decisions-requested-from-parques-it).

## Descripción general de seguridad

La aplicación activa es una aplicación de página única de Angular alojada en Vercel. Utiliza Firebase Authentication para el inicio de sesión con Google, Cloud Firestore para los registros de acceso y autorización, el almacenamiento Vercel Blob de lectura pública para los activos geoespaciales y los resultados generados, y un servicio FastAPI para las métricas de áreas personalizadas. Una implementación heredada de R/Shiny y Node/PostgreSQL permanece en el repositorio, pero no forma parte de la ruta de producción actual.

**La pregunta central de política para esta entrega técnica:** el diseño actual protege las _escrituras_ con mucha más solidez que las _lecturas_.

|                                                                    | Protección actual                                                                                                                    |
| ------------------------------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------ |
| Escrituras privilegiadas (publicación de manifiestos, cambios de roles en Firestore) | Autorización del lado del servidor: verificación del token de ID de Firebase + comprobación del rol en Firestore + indicadores explícitos de despliegue. |
| Lecturas (activos geoespaciales, métricas de polígonos personalizados)              | Se puede acceder sin autenticación de la aplicación; solo están protegidas por no figurar en listados, no mediante una comprobación de acceso.          |

TI de Parques debe decidir si este modelo de datos de investigación con lectura pública es aceptable o si los datos y el cálculo deben restringirse a usuarios aprobados.

## Límites de confianza actuales

```mermaid
flowchart TB
    User["Navegador del usuario"]
    Vercel["Aplicación de Angular alojada en Vercel"]
    Firebase["Firebase Authentication"]
    Firestore["Registros de acceso de Cloud Firestore"]
    Blob["Activos de lectura pública de Vercel Blob"]
    Metrics["Servicio de métricas de FastAPI para áreas personalizadas"]
    Publish["Endpoint protegido para la publicación de manifiestos"]

    User --> Vercel
    User --> Firebase
    User --> Firestore
    User --> Blob
    User -->|"Solicitar métricas de un área personalizada"| Vercel
    Vercel --> Metrics
    User -->|"Solicitud autenticada de un administrador"| Publish
    Publish --> Firestore
    Publish --> Blob
```

## Controles confirmados en el repositorio

- El inicio de sesión con Google mediante Firebase proporciona la identidad del usuario; los registros de usuarios de Firestore determinan el nivel de la aplicación y los privilegios administrativos. (El servicio de inicio de sesión con Google también contiene una ruta alternativa de demostración/simulación que se usa únicamente cuando Firebase está deshabilitado; esa ruta alternativa no es la ruta de producción y no debe citarse como evidencia de una autenticación real).
- Las reglas de seguridad de Firestore validan la estructura de los registros protegidos y deniegan de forma predeterminada todo acceso que no coincida.
- Toda cuenta nueva debe configurar un autenticador (TOTP, un código de 6 dígitos basado en el tiempo) antes de obtener acceso más allá del producto público. Nadie puede aprobar su propia solicitud SIRAP, ni siquiera los administradores, y solo los super-admins cambian los roles y el estado de las cuentas.
- El endpoint de publicación de manifiestos verifica un token de identidad de Firebase, comprueba el rol correspondiente en Firestore y exige indicadores explícitos de despliegue antes de permitir una escritura.
- Se espera que las credenciales privilegiadas de Blob y del servidor de Firebase se suministren mediante variables de entorno y se excluyan del control de código fuente. Las credenciales y otros valores de configuración confidenciales nunca deben copiarse en la documentación de la entrega técnica.
- La publicación de manifiestos crea versiones archivadas que permiten revertir el manifiesto activo.
- Las solicitudes al backend utilizan validación tipada y rechazan los tipos de geometría no admitidos y los identificadores de métricas desconocidos.

<a id="findings-and-risk-register"></a>
## Hallazgos y registro de riesgos

Cada hallazgo que aparece a continuación combina lo que se encontró, por qué es importante, la evaluación de probabilidad/impacto y el responsable que debe actuar; todo se consolidó en una sola tabla para evitar seguimientos duplicados.

## Decisiones prioritarias

- Aceptar las lecturas públicas sin autenticación de los activos geoespaciales publicados, o exigir una entrega privada autenticada (SEC-01).
- Elegir la ubicación a largo plazo de la API de métricas y si permanece sin autenticación (SEC-02).
- Conservar el inicio de sesión con Google mediante Firebase, o exigir un proveedor de identidad institucional de Parques.
- Construir el proyecto de Firebase propio de GTIC (Owners, facturación, dominios autorizados, copias de seguridad); consulte la [guía de configuración del proyecto de Firebase](./firebase-project-setup.md) y las notas de acceso más adelante en esta página. Las calificaciones de probabilidad/impacto del registro siguiente no cambian.

| ID     | Hallazgo                                                                                                                           | Por qué es importante                                                                                                                                                            | Probabilidad / impacto                                                | Respuesta requerida                                                                                                                                            | Responsable por confirmar                                    |
| ------ | ---------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------ |
| SEC-01 | Los activos geoespaciales son de lectura pública mediante URL.                                                                     | Los conjuntos de datos relacionados con conflictos, territorios indígenas, especies o consultas pueden requerir una decisión de política, incluso si técnicamente provienen de datos públicos. | Alta probabilidad por diseño; el impacto depende de la clasificación de los datos. | TI de Parques aprueba el acceso público o exige almacenamiento privado con entrega autenticada.                                                                | Seguridad de la información y responsables de datos de Parques |
| SEC-02 | El endpoint de métricas de polígonos personalizados no tiene autenticación de la aplicación ni límite de solicitudes.              | Las solicitudes complejas y repetidas podrían agotar la CPU o la memoria, o aumentar los costos operativos.                                                                      | Probabilidad e impacto moderados.                                     | Agregar una puerta de enlace de API o un proxy inverso con autenticación, límites de solicitudes, tiempos de espera, límites de complejidad de polígonos y monitoreo. | Equipo de la aplicación y responsable de infraestructura      |
| SEC-03 | Muchos niveles de la aplicación se aplican en la interfaz y no en el límite de los activos.                                        | Un control oculto en el navegador no impide el acceso directo a una URL pública.                                                                                                 | Depende de la clasificación de los datos de cada activo.              | Definir qué capacidades y conjuntos de datos realmente requieren autorización del lado del servidor.                                                          | Equipo de la aplicación                                       |
| SEC-04 | Los encabezados de seguridad de producción no están configurados explícitamente en el repositorio.                                 | La ausencia de protecciones del navegador aumenta la exposición al secuestro de clics, la inyección de contenido y la confusión de tipos de contenido.                           | Probabilidad moderada, impacto bajo a moderado.                       | Agregar encabezados de referencia; introducir Content Security Policy en modo de solo informe antes de aplicarla.                                              | Equipo de la aplicación                                       |
| SEC-05 | No se encontraron en el repositorio análisis de dependencias, alertas de seguridad, un procedimiento de respuesta a incidentes ni un plan de recuperación ante desastres. | Las vulnerabilidades o los incidentes operativos podrían pasar inadvertidos o gestionarse de manera inconsistente.                                              | Probabilidad moderada, impacto operativo alto.                        | Asignar responsables; definir procedimientos de análisis, alertas, rotación de credenciales, copias de seguridad, recuperación y escalamiento.                  | TI de Parques y dirección del proyecto                        |
| —      | Compromiso de las credenciales de escritura de Blob o de las credenciales administrativas de Firebase                             | Menor probabilidad, pero impacto crítico si ocurre.                                                                                                                               | Baja probabilidad, impacto crítico.                                   | Utilizar una bóveda de secretos administrada por Parques, privilegios mínimos, rotación documentada y actividad de publicación auditada.                       | TI de Parques                                                  |

<a id="security-decisions-requested-from-parques-it"></a>
## Decisiones de seguridad solicitadas a TI de Parques

- ¿Es aceptable el acceso público sin autenticación para todas las capas geoespaciales y los resultados generados que se publican actualmente?
- ¿Debe la aplicación utilizar un proveedor de identidad institucional de Parques en lugar del inicio de sesión con Google mediante Firebase?
- ¿El servicio de métricas debe ser público, autenticarse mediante una puerta de enlace de API, restringirse mediante una política de red o alojarse completamente en la infraestructura de Parques?
- ¿Quién será responsable del almacenamiento Blob, las credenciales del servidor, las copias de seguridad, el monitoreo, la gestión de vulnerabilidades y la respuesta a incidentes después de la entrega técnica? (GTIC es dueño de su proyecto de Firebase desde el comienzo.)
- ¿Qué requisitos de retención, auditoría, cifrado, clasificación de datos y privacidad de Colombia se aplican a los registros de usuarios, los registros de eventos y los conjuntos de datos de planificación?
- ¿Vercel es una plataforma de producción aprobada y qué estándares de WAF, encabezados, TLS, dominio y disponibilidad deben aplicarse?

<details>
<summary>Evidencia detallada del repositorio</summary>

- Autenticación y asignación de niveles: `frontend/src/app/core/services/auth.service.ts`
- Integración del cliente de Firebase: `frontend/src/app/core/services/firebase-client.service.ts`
- Flujo de identidad de Google (ruta de producción; también contiene una ruta alternativa de demostración/simulación que se usa únicamente cuando Firebase está deshabilitado): `frontend/src/app/features/auth/services/google-identity.service.ts`
- Política de autorización de Firestore: `firestore.rules`
- Endpoint protegido para la publicación de manifiestos: `frontend/api/dev/manifest-style-publish.ts`
- Validación y reversión de manifiestos: `frontend/layer-manifest/validate-manifest.mjs`, `frontend/layer-manifest/rollback-manifest.mjs`
- Enrutamiento del frontend al servicio de métricas: `frontend/vercel.json`
- Punto de entrada de FastAPI y política de CORS: `backend/app/main.py`
- Validación de solicitudes de polígonos: `backend/app/models.py`, `backend/app/polygon_metrics.py`
- Verificaciones de CI: `.github/workflows/ci.yml`
- Referencias de arquitectura relacionadas: `docs/architecture/data-flow-and-blob-storage.md`, `docs/handoffs/parques-it-auth-blob-storage-eng.md`, `docs/gtic-system-architecture-slides.md`

</details>

<a id="firebase-project-setup-and-access"></a>
## Configuración del proyecto Firebase y acceso

GTIC (Grupo de Tecnologías de Información y Comunicaciones) crea su propio proyecto de Firebase y es su dueño desde el comienzo. No se transfiere nada del proyecto de Spatial Lab, `dises-decision-making-tool`, y no se importa ninguna cuenta: todas las personas inician sesión de nuevo y configuran de nuevo su autenticador. El procedimiento paso a paso, la guía operativa del cambio de proyecto y el texto del caso de soporte de Google están en la [guía de configuración del proyecto de Firebase](./firebase-project-setup.md). Esta sección cubre lo que esa guía no cubre: quién controla qué, cómo obtienen acceso las cuentas y las copias de seguridad.

Esto no cierra la pregunta de política aún abierta de si el inicio de sesión con Google debe reemplazarse más adelante por un proveedor de identidad institucional. Tampoco es un estudio de capacidad: **no se ha ejecutado ninguna prueba de carga, de cuotas ni de saturación de Firebase**, y esta sección no afirma ninguna.

No copie claves del Admin SDK, JSON de cuentas de servicio ni otras credenciales privilegiadas en este documento, en tickets ni en el chat. La configuración web de Angular (`projectId` y otros campos públicos del cliente) no es un secreto privilegiado. Trate las credenciales de administrador únicamente como material de la bóveda. Spatial Lab nunca tiene una clave del proyecto de GTIC.

El proyecto propio de Spatial Lab, `dises-decision-making-tool`, es el antecedente que esta configuración copia. Notas anteriores sobre el flujo de inicio de sesión están en [`parques-it-auth-blob-storage-eng.md`](../parques-it-auth-blob-storage-eng.md); ese archivo está reemplazado en lo que respecta a la arquitectura y debe usarse solo como contexto de fondo.

Hay dos roles de «propietario» distintos, y Parques necesita ambos:

| Capa | Qué controla | Dónde reside |
| --- | --- | --- |
| Google Cloud / Firebase **project Owner** | Facturación, dominios autorizados, proveedores de Auth, despliegues de reglas de Firestore, exportaciones, IAM | Firebase Console / Google Cloud IAM |
| **super-admin** de la aplicación | Asignar roles y regiones SIRAP, nombrar administradores regionales SIRAP, restablecer autenticadores perdidos | Cloud Firestore `users/{uid}` |

### 1. Owners del proyecto y facturación

GTIC elige el proyecto de Google Cloud, su nombre y ID, dónde queda dentro de la organización de GTIC, quiénes son los Owners y la cuenta de facturación. Spatial Lab no necesita saber nada de esto (pasos 1 y 2 de la guía).

- Designe al menos dos cuentas de Google de GTIC como **Owner**. Prefiera cuentas institucionales, no Gmail personal, si la política de Parques lo exige. Owner es suficiente; no invente roles personalizados adicionales a menos que la política de IAM de Parques indique lo contrario.
- Vincule una cuenta de facturación de GTIC (plan Blaze). La actualización a Identity Platform que necesita la configuración del autenticador solo se ejecuta en un proyecto con facturación.
- Confirme quién recibe las alertas de presupuesto y que las facturas lleguen a un centro de costos de Parques.
- No almacene números de cuentas de facturación, instrumentos de pago ni claves de API en esta entrega técnica.
- Verifique que un Owner pueda abrir Authentication, Firestore, Billing e IAM.

### 2. Dominios autorizados

En Firebase Authentication → Settings → Authorized domains, conserve únicamente los hosts que deban poder completar el inicio de sesión con Google. El paso 7 de la guía los agrega con un script, que solo agrega y nunca quita:

- `localhost` (desarrollo local; solo proyectos de prueba)
- Los dominios propios del proyecto, `<site>.firebaseapp.com` y `<site>.web.app` (las páginas auxiliares de inicio de sesión de Firebase; existen una vez que el paso 8 crea el sitio de Hosting predeterminado)
- El sitio de prueba de GTIC, `test-priorizandolanaturaleza.parquesnacionales.gov.co`
- El host de producción, que se agrega de la misma forma cuando exista. No agregue un dominio que aún responda 404.

Cuando la lista sea correcta, pida a un Owner de GTIC que complete un inicio de sesión con Google en el sitio y en localhost. Un dominio ausente de esta lista se ve como un inicio de sesión roto, no como un error de la aplicación.

### 3. Revisar Authentication y Firestore

- La **identidad** es Firebase Authentication (inicio de sesión con Google). La **autorización** es Cloud Firestore. Iniciar sesión no otorga por sí solo privilegios de Decision Maker, Manager o admin.
- Deje habilitado el proveedor de inicio de sesión con Google hasta que Parques elija formalmente un proveedor de identidad distinto. El proveedor Email/Password está activo en un proyecto de prueba y apagado en producción (paso 5 de la guía).
- GTIC despliega `firestore.rules` desde este repositorio con el paso 10 de la guía. Las reglas deniegan de forma predeterminada todo acceso que no coincida.
- Colecciones principales que conviene conocer (no pegue el contenido de los documentos en tickets):

| Colección | Propósito |
| --- | --- |
| `accessRequests/{uid}` | Solicitudes retiradas de aprobación de cuentas. Los documentos antiguos permanecen almacenados; las reglas deniegan todo acceso del cliente |
| `users/{uid}` | Registros de usuarios: `status`, `tier`, `role`, concesiones SIRAP, `mfaEnrolledAt` (la hora en que la propia persona configuró su autenticador) |
| `userDirectory/{uid}` | Fila con el nombre y el correo de cada usuario activo, que escribe únicamente la propia persona al iniciar sesión |
| `sirapAccessRequests/{uid}_{sirapId}` | Solicitudes de acceso a datos SIRAP por región |
| `users/{uid}/savedSolutionScenarios/{id}` | Escenarios guardados de las personas con sesión iniciada (datos de usuario; incluirlos en las copias de seguridad) |
| `mail` | Reservada para documentos de notificación a administradores; nada en la aplicación la escribe hoy y las reglas deniegan el acceso del cliente |

- Las credenciales privilegiadas del servidor (Firebase Admin / cuentas de servicio) permanecen en una bóveda de secretos de Parques.
- La Metrics API lee Firebase con su propia cuenta de servicio dedicada, `dmt-metrics-api-firebase`, que solo tiene Firebase Authentication Admin y Cloud Datastore User. El paso 11 de la guía la crea. El montaje y la rotación están en la guía operativa de la VM de la Metrics API (disponible solo en inglés: `docs/handoffs/parques-it/english/reception/metrics-api-vm-runbook.md`).

### 4. Cómo obtienen acceso las cuentas

La identidad de Google y el acceso a la aplicación son independientes. Nadie aprueba las cuentas ordinarias.

- **Cuentas nuevas.** La persona inicia sesión con Google, lo que crea su propio registro predeterminado `users/{uid}` (`role: user`, `tier: 2`, `status: active`, sin regiones). Luego debe configurar un autenticador antes de obtener acceso más allá del nivel público. Las reglas permiten que una persona cree solo ese registro predeterminado, y nadie puede aprobarse a sí mismo, ni siquiera los administradores.
- **Roles y estado de la cuenta.** Solo los super-admins cambian los roles y el estado de la cuenta.
- **Acceso a datos SIRAP.** Después de la configuración, la persona puede solicitar Orinoquía y/o Eje Cafetero. Un super-admin, o un administrador regional de ese SIRAP, aprueba o deniega la región. Un administrador regional solo puede conceder una región a una persona que ya tenga una de sus regiones o que tenga una solicitud pendiente para esa región. La denegación quita esa región de `allowedSirapIds` sin eliminar la cuenta de Google.
- **Bloqueo a nivel de cuenta.** Establezca `users/{uid}.status` en `denied`; el siguiente inicio de sesión de la persona termina con un mensaje de «cuenta no activa». La consola de administración no tiene un control para esto, por lo que un super-admin o un Owner del proyecto lo hace en Firestore Console. No deje como `status: active` a quien quiera bloquear.
- **Autenticador perdido o eliminado.** Un super-admin lo restablece desde la consola de administración después de verificar la identidad. Los pasos están en la versión en inglés: `docs/handoffs/parques-it/english/reception/service-users-and-permissions.md`.
- Los administradores regionales SIRAP **no pueden** cambiar roles ni restablecer autenticadores. Solo pueden conceder o revocar las regiones SIRAP que administran.

### 5. Primer super-admin y promoción del personal de Parques

Un proyecto nuevo de GTIC empieza sin ningún super-admin, así que un Owner del proyecto asigna el primero con el paso 13 de la guía.

- La persona inicia sesión una vez con Google y configura un autenticador (el primer inicio de sesión crea su registro `users/{uid}`). Luego un Owner del proyecto ejecuta `13-bootstrap-super-admin.mjs --project <id> --email <persona>`, que define `role: super-admin`, `tier: 3`, `status: active`. Se niega a continuar si la persona no ha iniciado sesión o aún no tiene un autenticador. La persona cierra sesión y vuelve a iniciarla con un código. No comparta su uid en este documento.
- Después, ese super-admin promueve a todas las demás personas desde la consola de administración, eligiendo el rol **Super admin**.
- Promueva al menos a dos super-admins de GTIC para que una salida no bloquee los cambios de rol ni los restablecimientos de autenticador.
- El nivel 3 (Manager) pertenece solo a los super-admins; cualquier otro rol activo es nivel 2 (Decision Maker). El rol separado `science_publisher` está retirado.

### 6. Administradores regionales SIRAP frente al administrador global

Estos son roles de la aplicación en `users/{uid}`, no roles de IAM de Google Cloud.

| Rol | Señales en Firestore | Qué pueden hacer | Qué no pueden hacer |
| --- | --- | --- | --- |
| Administrador global / super-admin | Usuario activo con `role: super-admin` (registros antiguos: `isSuperAdmin`, `isAdmin` o `role: admin`) | Cambiar roles y el estado de las cuentas, asignar otros super-admins, asignar administradores regionales, conceder o revocar cualquier SIRAP, restablecer el autenticador perdido de otra persona | Aprobar su propia solicitud SIRAP; restablecer su propio autenticador |
| Administrador regional SIRAP | Usuario activo con `role: sirap-admin` y `administeredSirapIds` definido (y que no sea super-admin) | Listar usuarios activos que tienen un SIRAP que administran y leer a quien tenga una solicitud pendiente para él; conceder una región solo a quien ya tenga una de las suyas o tenga una solicitud pendiente para ella; denegar o revocar el acceso SIRAP **solo** para esas regiones | Cambiar roles directamente o los indicadores de super-admin; restablecer autenticadores; administrar un SIRAP que no se les asignó |
| Usuario SIRAP | Usuario activo con `role: sirap-user` y solo `allowedSirapIds` | Usar la línea de producto SIRAP para las regiones concedidas | Administrar a nadie más |

Asigne administradores regionales escribiendo `administeredSirapIds` como `orinoquia` y/o `eje-cafetero`. Existen ocho etiquetas SIRAP en el producto; **solo Orinoquía y Eje Cafetero tienen datos publicados actualmente**, y las reglas de Firestore solo aceptan esos dos ID.

Un administrador regional no es Owner del proyecto de Cloud. No otorgue Owner de Google Cloud a quienes solo necesitan aprobar solicitudes de acceso regional.

### 7. Copias de seguridad y exportaciones

Hoy este repositorio no documenta ningún ejercicio de copia de seguridad o restauración de Firebase. Un proyecto nuevo no tiene nada de esto configurado, así que GTIC debería, antes de salir a producción:

- Habilitar o confirmar **exportaciones administradas de Cloud Firestore** programadas hacia un bucket de Cloud Storage de Parques. Incluya las subcolecciones (escenarios guardados).
- Exportar los usuarios de Authentication si la política de identidad/retención de Parques exige una copia de las cuentas vinculadas a Google.
- Confirmar si la recuperación a un punto en el tiempo de Firestore está activada; habilítela si el RPO de Parques lo requiere.
- Almacenar las exportaciones en un bucket privado de Parques, no en Vercel Blob público.
- Registrar quién puede ejecutar una restauración y probar una restauración en un proyecto que no sea de producción si la política de recuperación ante desastres de Parques lo exige.

Esto es higiene de copias de seguridad, no una prueba de carga, y no mide las cuotas de Auth ni de Firestore con usuarios concurrentes.

### 8. Cambio desde el proyecto de Spatial Lab

El proyecto de GTIC no depende de nada del de Spatial Lab. La guía operativa del cambio de proyecto está en la sección 4 de la [guía de configuración](./firebase-project-setup.md#4-guía-operativa-del-cambio-de-proyecto). Antes de salir a producción, GTIC confirma que:

- La API desplegada y el sitio compilado nombran el ID del proyecto de GTIC. Una búsqueda en el despliegue no encuentra `dises-decision-making-tool`.
- La clave de Firebase de Spatial Lab fue quitada de la API de GTIC.
- Un Owner de GTIC inició sesión en la aplicación, asignó un super-admin (paso 13) y resolvió una solicitud de acceso SIRAP de prueba, concediendo y revocando una región SIRAP.
- El caso de soporte de Google para el enlace de acción de los correos está respondido (paso 12 de la guía) antes de que alguien configure un autenticador.

Spatial Lab conserva su propio proyecto para su propio uso. Los escenarios guardados en ese proyecto permanecen allí. Conserve esta sección como el registro del operador.
