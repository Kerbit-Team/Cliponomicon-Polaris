# Enlaces temporales

**Estado:** HECHO 2026-11-29, archivado
**Backlog:** B-069 · **Requisitos:** RF-12 · **Conduce:** SrSpooderman

| Fase | Se ocupa de | Necesita | Estado |
|---|---|---|---|
| A | Tabla, dominio del enlace en `access` y rutas para crear, listar y revocar | — | `HECHA (2026-11-29)` |
| B | Rutas `/links/{code}`: detalle, ficheros, MP4 para incrustar, reacciones y favoritos | A | `HECHA (2026-11-29)` |
| C | Pantalla del backoffice, ajustes y tarea que borra los enlaces viejos | A | `HECHA (2026-11-29)` |

## El encargo

> «ya está mergeada, vamos con los enlaces temporales» (SrSpooderman, 2026-11-29)

Es lo siguiente de la fase 2 de [2026-11-24-fases-v2.md](../2026-11-24-fases-v2.md), tras la ACL (B-068).

### Respondido al escribir el plan (2026-11-29)

- **¿Quién crea un enlace?** El dueño del clip y los admins, igual que con las reglas de la ACL. Un enlace puede abrir
  un clip a quien las reglas dejan fuera, así que solo lo crea quien controla las reglas.
- **¿Qué acciones da un enlace?** Las cuatro de la ACL, una a una: ver, descargar, interactuar e incrustar. Quien lo
  crea las elige.
- **¿Cuánto dura?** Siempre caduca. Quien lo crea elige la duración, con un valor por defecto y un máximo en
  Configuración: **7 días por defecto y 30 como máximo**. Ningún enlace dura para siempre.
- **¿Cómo se guarda el código?** Solo su hash, como el código de un solo uso de OIDC (decisión 29). La URL completa se
  enseña una vez, al crearlo. Las listas muestran el principio del código, el clip y la caducidad, pero no permiten
  copiarlo otra vez.
- **¿Qué URL usa quien lo recibe?** Rutas propias: `GET /links/{code}` da el clip, y sus ficheros están en
  `/links/{code}/stream`, `/download` y `/thumbnail`. La URL no enseña el id del clip, y cualquier fallo da el mismo
  404 sin revelar si el clip existe (decisión 28b). El frontend necesita una página «clip desde un enlace».
- **«Interactuar» en un enlace abierto a cualquiera:** hace falta cuenta. Un anónimo con el enlace puede ver (y
  descargar o incrustar si el enlace lo permite), pero para reaccionar o guardar en favoritos inicia sesión.
- **¿Cómo reacciona o guarda en favoritos quien llega por el enlace?** Con rutas bajo `/links`: `POST`/`DELETE`
  `/links/{code}/reactions` y `/links/{code}/favorite`, validadas con el enlace. El favorito queda guardado; en «Mis
  favoritos» aparece solo mientras la ACL del clip le deje verlo, como ahora, no por el enlace.
- **¿Qué significa «incrustar» en un enlace?** Una URL directa del vídeo: `/links/{code}/clip`, el MP4 solo, como
  `/clip/{id}`, para pegarlo en Discord o en un reproductor. Sin «incrustar», el vídeo se ve solo desde la página del
  frontend, con `/stream`.
- **¿Dónde se gestionan?** En la API y en el backoffice. API: `GET /me/links`, `GET /videos/{id}/links`, `POST` para
  crear y `DELETE` para revocar. Backoffice: pantalla «Enlaces temporales» para admins, con todos los enlaces, filtros
  y revocación.
- **¿Qué se hace con los caducados o revocados?** Se borran 30 días después de caducar o de revocarse, con una tarea
  programada. Mientras tanto salen en las listas, marcados. Los 30 días son un ajuste en Configuración.
- **¿Se registra el uso?** Usos y último uso: cada apertura de `/links/{code}` suma 1 y guarda la fecha; las
  peticiones de ficheros no cuentan. Sin límite de usos.
- **Lo que sigue por analogía con la ACL**, dicho al proponer el plan y aceptado con el *adelante*:
  - al borrar un clip, el flujo de borrado borra también sus enlaces;
  - un admin que crea o revoca un enlace de un clip ajeno queda en la auditoría; el dueño con su propio clip, no.

## Contra qué corre

- **Decisión 28** ([decisions.md](../../notes/decisions.md)): código de unos 22 caracteres URL-safe (~128 bits) generado
  con `secrets`; `access` valida que exista, no haya caducado y no esté revocado; el enlace concede solo su clip, con
  su ACL, que prevalece sobre la del clip; las peticiones de ficheros llevan el código y se validan otra vez; un enlace
  inválido, caducado o revocado da un error genérico.
- **Decisión 27** y el módulo `access` ([AGENTS.md](../../../app/modules/access/AGENTS.md)): `CheckAccess`, `ClipFacts`,
  `can_manage` y la caché de la decisión 27c. Los enlaces no cambian las reglas, así que no vacían esa caché.
- **Decisión 39 y 40**: los enlaces se exportan con «Acceso» y se reasignan al fusionar cuentas. Se hará en esos
  trabajos; el modelo de datos lo debe permitir (el creador es una columna `created_by`).
- **Contrato con el frontend:** las rutas actuales no cambian. Las nuevas se anuncian en
  [release-v2.md](../../notes/release-v2.md) (acordado 2026-11-28: el frontend se adapta a la API).
- **Ajustes:** van en una `SettingsSection` de `access`, se leen con `read_settings` en cada uso y entran en la tabla
  «Ajustes disponibles» del README.

## Lo que se encontró

- El dominio de la ACL ya tiene las cuatro acciones (`Action`) y `can_manage(actor, scope, owner)`, que sirve para
  decidir quién crea un enlace.
- Las rutas de ficheros viven en `media/entrypoints/routes.py` (`/videos/{id}/download`, `/stream`, `/thumbnail`,
  `/clip/{id}` y `/clip/{id}/h264`) y piden permiso a `CheckAccess`. Las rutas `/links/{code}/…` reutilizarán su
  entrega, cambiando solo la pregunta de permiso.
- El borrado de un clip ya lanza la orden `access.clip_rules.delete` (`access/domain/jobs.py`) en el flujo
  `videos.clip.deletion`; los enlaces del clip se pueden borrar en el mismo trabajo.
- Las tareas programadas son crons del orquestador que arrancan un flujo normal (decisión 21), como
  `orchestration.flows.purge` con sus días de retención en `OrchestrationSettings`.
- El documento de requisitos de V2 no está en el repo; RF-12 se cita por id.

## Fase A: enlaces y su gestión

- [x] Dominio en `access/domain/links.py`: `TemporaryLink` (id, clip, `code_hash`, prefijo visible, audiencia
  «cualquiera» o «registrados», acciones, caducidad, `revoked_at`, `created_by`, `created_at`, usos y último uso),
  `admits(actor, action, now)` y el generador del código con `secrets`.
- [x] Puerto `TemporaryLinkRepository` y su fake en `tests/fakes.py`; repositorio SQLAlchemy, modelo y migración con
  `downgrade`, registrada en `app/bootstrap/models.py`.
- [x] Casos de uso `ManageLinks`: crear (valida la caducidad contra el máximo, aplica el valor por defecto), listar los
  míos, listar los de un clip y revocar. Permisos con `can_manage`; auditoría como `ManageRules`.
- [x] `AccessSettings` con `link_default_days`, `link_max_days` y `link_retention_days`; la fase C los enseña en
  Configuración, pero se leen desde ya.
- [x] Rutas `POST`/`GET /videos/{id}/links`, `DELETE /videos/{id}/links/{link_id}` y `GET /me/links`, con sus schemas.
  La respuesta de `POST` es la única que lleva la URL completa.
- [x] Al borrar un clip se borran sus enlaces, en el trabajo `access.clip_rules.delete`.
- [x] Tests: dominio, casos de uso, repositorio contra MySQL (`tests/db`) y HTTP (401, 403, 404, 422, 201, 204).
- [x] `api.md`, `release-v2.md`, `AGENTS.md` de `access` y README (ajustes).

## Fase B: usar un enlace

- [x] Caso de uso `OpenLink`: busca por el hash, comprueba caducidad, revocación y audiencia, y responde con el clip o
  con un único error «enlace no válido». Al abrirlo con `GET /links/{code}`, suma un uso y guarda la fecha.
- [x] `GET /links/{code}`: el detalle del clip, con el mismo schema que `GET /videos/{id}` más las acciones que da el
  enlace.
- [x] Ficheros: `/links/{code}/stream` y `/thumbnail` («ver»), `/download` («descargar») y `/clip` («incrustar»), con
  la entrega de `media`. No cuentan como uso.
- [x] `POST`/`DELETE /links/{code}/reactions` y `/links/{code}/favorite`, con «interactuar» y sesión obligatoria.
- [x] Toda respuesta de fallo es el mismo 404 con el mismo cuerpo: código inexistente, caducado, revocado, clip
  borrado, audiencia que no encaja o acción que el enlace no da. Un test lo compara caso por caso.
- [x] Tests HTTP y de casos de uso; `api.md`, `release-v2.md` y `AGENTS.md` de `access`, `media` e `interactions`.

## Fase C: backoffice, ajustes y limpieza

- [x] Pantalla «Enlaces temporales» (admins): todos los enlaces con clip, creador, acciones, caducidad, estado (activo,
  caducado, revocado) y usos; filtros por estado y búsqueda por clip o creador; revocar.
- [x] Los tres ajustes en Configuración.
- [x] Tarea programada `access.links.purge`: borra los enlaces caducados o revocados hace más de
  `link_retention_days` días.
- [x] Tests de la pantalla con `MateuTest`, de la tarea y del ajuste con el fixture `configure`.
- [x] `backoffice.md`, `events.md` (la orden nueva), README y `release-v2.md`.

## Cómo se verá

- **Tests** con fakes y contra MySQL, como la ACL.
- **En el stack de desarrollo** (`./run up`), con `curl`:
  - un clip con la regla «anónimos, bloquear, ver»; su dueño crea un enlace para cualquiera con «ver»;
  - un anónimo abre `/links/{code}` y su `/stream`, pero no `/download`, y `GET /videos/{id}` le sigue dando 403;
  - el enlace revocado, o caducado (creado con una caducidad corta), da el mismo 404 que un código inventado;
  - los usos suben al abrir el enlace y no al pedir ficheros.
- **La pantalla** por la API de Mateu (`/backoffice/mateu/v3/sync`). Si la sesión sigue sin navegador, se dice en la
  MR y queda para quien revisa.
- Los usuarios, clips y enlaces de prueba se borran al acabar.

## Preguntas abiertas

Nada: todo lo preguntado al escribir el plan está respondido en *El encargo*.

## Fuera de este plan

- Reasignar los enlaces al fusionar cuentas (decisión 40) y exportarlos (decisión 39): en sus trabajos.
- La entrega con `X-Accel-Redirect` (B-040).
- Límite de usos por enlace: se descartó al preguntar el uso.
- Enlaces a varios clips o a una categoría: la decisión 28 los limita a un clip.

## Cómo quedó

- **Fase A (2026-11-29):**
  - Lo construido:
    - `TemporaryLink` en `access/domain/links.py`;
    - `ManageLinks` en `access/application/links.py`;
    - la tabla `temporary_links` (migración `f3c9a1d7b5e2`);
    - las rutas en `videos/entrypoints/link_routes.py`, con `ClipLinks`, que carga el clip.
  - El código son 22 caracteres de `secrets.token_urlsafe(16)`. Se guarda su SHA-256 y sus 6 primeros caracteres.
  - **`AccessSettings` está en `access/wiring.py`, no en `public.py`.** El `domain` de `videos` e `interactions`
    importa `access/public.py`. Con la sección allí, arrastraba el módulo de ajustes, que usa SQLAlchemy, y
    `lint-imports` rompía «domain sin FastAPI ni SQLAlchemy».
  - **La sección «Acceso» ya sale en Configuración.** Al registrarla para leerla, el backoffice la enseña sola. En la
    fase C queda comprobar la pantalla.
  - `GET /me/links` va paginado (`limit`, `offset`, `total`), como `/interactions/me/video-favorites`. La lista de un
    clip no se pagina, como sus reglas.
  - Si el valor por defecto supera el máximo, se usa el máximo.
  - Revocar un enlace ya revocado responde 204 y conserva la primera fecha.
  - Probado en el stack de desarrollo:
    - migración arriba, abajo y arriba en MySQL;
    - con un admin y un usuario de prueba: 401 sin sesión, 403 para otro usuario, 422 con una duración de más,
      y 201 con un código de 22 caracteres;
    - en MySQL, el hash y el prefijo coinciden con el código, y el código no está guardado;
    - `/me/links` sin código, revocación con el estado `revoked`, y auditoría `access.link.create` y
      `access.link.revoke`.
    - Los usuarios, sesiones, enlaces y auditoría de prueba se borraron.
- **Fase B (2026-11-29):**
  - `OpenLinks` y `LinkGrant` (`access/application/links.py`). Un `LinkGrant` responde a `can()` como `CheckAccess`,
    desde el enlace. Los casos de uso que ya había (`GetVideo`, `FavoriteVideo`, `ReactToVideo`) lo reciben y sirven
    el clip sin saber de enlaces.
  - **Las rutas no están todas en un fichero nuevo.** Las excepciones de `lint-imports` (que solo pueden reducirse)
    dejan usar `interactions` desde `videos/entrypoints/routes.py`, no desde otro fichero. Por eso:
    - `GET /links/{code}` vive en `videos/entrypoints/routes.py`;
    - los ficheros, en `media/entrypoints/routes.py`;
    - las reacciones y el favorito, en `interactions_routes.py`, en un segundo router sin el prefijo
      `/interactions`.
  - Las rutas de ficheros de `media` se partieron en dos: la comprobación de acceso y la respuesta
    (`_stream_response`, `_download_response`, `_clip_response`, `_thumbnail_response`). Las de `/videos/{id}` no
    cambian de comportamiento.
  - El detalle por enlace es `GET /videos/{id}` más `link_actions` y `link_expires_at`.
  - Un código de más de 64 caracteres se busca como inexistente, para que dé el mismo 404 y no un 422.
  - Sin sesión, reaccionar o guardar en favoritos por un enlace da 401 antes de mirar el enlace. Esa respuesta no dice
    nada del clip.
  - No hay `GET /links/{code}/reactions`: el detalle ya trae las reacciones.
  - Probado en el stack de desarrollo, con un clip `ready` bloqueado para anónimos:
    - el anónimo recibe 403 en `/videos/{id}` y en su `/stream`;
    - con un enlace de «ver», abre `/links/{code}`, su `/stream` (un MP4) y su `/thumbnail`, pero `/download` y
      `/clip` dan 404;
    - los usos suben a 1 tras una apertura y varias peticiones de ficheros;
    - un código inventado, el enlace revocado y el caducado dan el mismo `404 Link not found`.
    - La regla, los enlaces, la auditoría, la sesión y el usuario de prueba se borraron, y se vació la caché de la ACL.
- **Fase C (2026-11-29):**
  - Pantalla «Enlaces temporales» (`TemporaryLinksListing`, ruta `temporary-links`) sobre `LinksConsole`.
  - Tarea `access.links.purge` (`orchestration/flows/link_purge.py`, cada día a las 04:15 UTC, se lanza al iniciar si
    se perdió) con `PurgeOldLinks`.
  - **«Revocar» es un botón de la barra con confirmación, no el borrado de Mateu.** Revocar no borra el enlace, y el
    botón «Delete» de Mateu habría dicho otra cosa.
  - **El ajuste de los días se prueba en la pantalla de Configuración** (`tests/db/test_settings_backoffice.py`) y en
    la purga, que recibe los días. No se usó el fixture `configure`.
  - Tres tests que ya enumeraban las órdenes y las tareas programadas incluyen ahora la nueva.
  - Probado en el stack de desarrollo, por la API de Mateu y con un admin de prueba:
    - el menú tiene «Enlaces temporales»;
    - la pantalla muestra el título, «Revocar» con confirmación, los estados y las acciones en castellano, y no
      muestra ningún código;
    - sin sesión da 403, y «Configuración › Acceso» da 403 a un admin, porque es solo para super_admin;
    - la purga, ejecutada con su manejador real contra MySQL, borró el enlace revocado hace 40 días y dejó el
      revocado hoy y el activo.
    - El usuario, los enlaces, la sesión y la auditoría de prueba se borraron.
  - **Sin probar en un navegador:** la sesión no tenía navegador. Queda mirar la pantalla con `./run up`.
  - El orquestador no estaba en marcha en el stack, así que la tarea programada no se vio lanzarse sola. Su
    declaración está cubierta por `tests/db/test_scheduler.py` y la pantalla «Tareas programadas».

## Al terminar

La MR de la última fase pasa las conclusiones a las notas, mueve este fichero a `docs/plans/archive/` y deja el estado
en `HECHO`.
