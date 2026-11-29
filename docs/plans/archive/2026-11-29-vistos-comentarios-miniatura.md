# Vistos, comentarios y miniatura

**Estado:** HECHO 2026-11-29, archivado
**Backlog:** B-070, B-071, B-074 · **Requisitos:** RF-02, RNF-02, RF-06.2, RNF-11 · **Conduce:** SrSpooderman

| Fase | Se ocupa de | Necesita | Estado |
|---|---|---|---|
| A | Vistos: tabla, rutas, campos y filtro en los listados | — | `HECHA (2026-11-29)` |
| B | Comentarios: tabla, rutas, contador y pantalla del backoffice | — | `HECHA (2026-11-29)` |
| C | Miniatura: instante o imagen propia, flujo del orquestador y estado | — | `HECHA (2026-11-29)` |

## El encargo

> «haz la mr y seguimos» (SrSpooderman, 2026-11-29), tras cerrar los enlaces temporales. Lo siguiente de la fase 2 de
> [2026-11-24-fases-v2.md](../2026-11-24-fases-v2.md) es «vistos, comentarios y miniatura».

### Respondido al escribir el plan (2026-11-29)

- **Organización:** un plan con tres fases, una rama y una MR por fase. El orden es vistos, comentarios y miniatura,
  porque la miniatura es lo más grande: necesita trabajos del worker y un flujo del orquestador.

**Vistos (B-070):**

- **Qué se guarda:** una fila por usuario y clip, con:
  - visto sí o no;
  - la fecha de la primera y de la última visualización;
  - el número de visualizaciones;
  - el origen y el dispositivo de la última.
  - Encaja con la decisión 40, que al fusionar cuentas conserva la primera fecha y la última. No hay historial de cada
    visualización.
- **Origen y dispositivo:** el origen sale de una lista fija: `carousel`, `direct`, `search`, `external` (Discord u otro
  sitio), `link` (un enlace temporal) y `other`. Un origen desconocido da 422. El dispositivo es texto libre corto, de
  hasta 50 caracteres (por ejemplo `web` o `android`).
- **Filtro en los listados:** `GET /videos?seen=true|false`, solo con sesión; sin ella da 401. Va en el SQL, así que
  las páginas y el total salen bien.
- **Desmarcar** (`DELETE /videos/{id}/seen`): la fila se queda con `seen=false`. Las fechas y el contador se
  conservan, y la siguiente visualización vuelve a marcarla. Mientras está desmarcado, `seen_at` sale vacío en los
  listados.
- **Marcar todos** (`POST /videos/seen` con «todos»): marca todos los clips que la ACL me deja ver ahora; uno que
  aparezca después no queda visto. Con una lista de ids, los clips que no puedo ver o que no existen se saltan y se
  cuentan en la respuesta.
- **Por un enlace temporal:** `POST /links/{code}/views`, con sesión y un enlace que da «ver». Registra la
  visualización con origen `link`, aunque la ACL del clip sola no le dejara verlo. Los anónimos no registran nada. En
  sus listados, el clip sale visto solo si la ACL le deja verlo.

**Comentarios (B-071):**

- **Leer y escribir:** leer necesita «ver» en el clip, como el contador de reacciones; comentar necesita «interactuar»
  (decisión 34). Por un enlace temporal: `GET /links/{code}/comments` con «ver» y `POST` con «interactuar», como las
  reacciones.
- **Límites y orden:**
  - texto de 1 a 2000 caracteres tras quitar los espacios de los extremos; el máximo es un ajuste de Configuración;
  - `GET /videos/{id}/comments` paginado (`limit`, `offset`, `total`), del más antiguo al más nuevo, como una
    conversación;
  - los borrados se quedan en su sitio como «comentario eliminado».
- **Backoffice:** pantalla «Comentarios» para admins:
  - todos los comentarios, el más nuevo primero, con clip, autor, texto y estado (visible, editado, eliminado);
  - búsqueda por clip, autor o texto;
  - «Borrar»: borrado lógico, con quién lo hizo.
- **Contador:** `comment_count` en `GET /videos` y `GET /videos/{id}`. Cuenta los comentarios no borrados y se calcula
  en la misma consulta del listado.

**Miniatura (B-074):**

- **Normalizar una imagen subida:** se hace con el FFmpeg que ya tiene el worker, sin paquetes nuevos. La imagen se
  decodifica y se vuelve a escribir como JPEG, de 1280 px de ancho como mucho y con su proporción. Así se quitan EXIF,
  GPS y cualquier otro contenido. Es el mismo formato de las miniaturas de hoy, así que `/thumbnail` no cambia.
- **Instante por defecto:** el procesado normal lee de Configuración el instante por defecto (0 s), en vez del segundo
  1 fijo. Eso arregla B-128 (un clip de 1 s o menos falla porque no hay fotograma en el segundo 1). Las miniaturas que
  ya existen no cambian.
- **Cómo se pide:** una sola ruta, `PUT /videos/{id}/thumbnail`:
  - JSON `{"at_seconds": 12.5}` para un instante;
  - multipart con un campo `image` para una imagen subida.
  - Las dos responden 202 al momento (el trabajo lo hace el worker), y la miniatura anterior se queda hasta que la
    nueva está lista.
- **Seguimiento:** el detalle del clip trae:
  - `thumbnail_status`: `ready`, `pending` (hay un cambio en curso) o `failed` (falló el último cambio, y la miniatura
    anterior se queda);
  - `thumbnail_error`, con un motivo corto en castellano.
  - Un `PUT` nuevo mientras hay uno en curso sustituye la petición: gana el último.
- **Tamaño máximo de una imagen subida:** 5 MB, ajustable en Configuración. Una más grande se rechaza con 413 antes de
  guardarla.

### Respondido a mitad de trabajo

- **Fase A (2026-11-29):** el filtro `?seen=` une `video_views` (de `interactions`) en el SQL del listado de `videos`.
  Se acepta una excepción nueva en `.importlinter`, `videos.infrastructure.repository ->
  interactions.infrastructure.models`, marcada con B-099 como la de «Mis favoritos».
- **Fase B (2026-11-29):**
  - editar un comentario propio pide «interactuar», como comentar; borrarlo solo pide ser su autor;
  - un admin que borra un comentario ajeno en un clip ajeno queda en la auditoría (`interactions.comment.delete`);
    el dueño del clip que modera el suyo, no, como con las reglas y los enlaces.
- **Fase C (2026-11-29):**
  - `thumbnail_url` lleva una versión (`?v=<n>`, columna `thumbnail_version`) que sube con cada cambio, para que el
    navegador no enseñe la anterior de su caché; la ruta ignora `?v`;
  - un admin que cambia o restablece la miniatura de un clip ajeno queda en la auditoría (`media.thumbnail.change`).

## Contra qué corre

- **Decisión 33 (vistos):**
  - el visto lo dispara el frontend al empezar la reproducción, no `/stream`;
  - rutas `POST /videos/{id}/views`, `PUT`/`DELETE /videos/{id}/seen` y `POST /videos/seen`;
  - `seen` y `seen_at` en los listados, solo con sesión.
- **Decisión 34 (comentarios):**
  - comentar lo decide la ACL («interactuar»);
  - el autor edita y borra los suyos; el dueño del clip y los admins borran, pero no editan; nadie edita los ajenos;
  - «editado» con fecha;
  - borrado lógico con quién lo borró.
  - Lineales en V2, con la columna `parent` preparada pero sin usar (B-071).
- **Decisión 36 (miniatura):**
  - `at_seconds` con decimales, entre 0 y la duración;
  - `PUT`/`DELETE /videos/{id}/thumbnail` para el dueño y los admins;
  - JPEG, PNG o WebP normalizados por el worker, con tamaño máximo configurable;
  - la anterior se mantiene hasta que la nueva esté lista;
  - instante por defecto de 0 s, configurable;
  - trabajos `jobs.media.thumbnail.extract` y `jobs.media.thumbnail.normalize` en un flujo «cambio de miniatura»,
    con los eventos `media.thumbnail.updated` y `media.thumbnail.failed`, ya listados en
    [events.md](../../notes/events.md).
- **Decisión 40 (fusión de cuentas):** el modelo debe permitir quedarse con un visto, con su primera y su última
  fecha, y reasignar los comentarios. La fusión en sí no es de este plan.
- **ACL** (decisión 27) y **enlaces temporales** (decisión 28): todo lo nuevo pregunta a `CheckAccess`, o a un
  `LinkGrant` en las rutas `/links/{code}`.
- **Contrato con el frontend:** los campos nuevos se añaden sin quitar ninguno, y cada cambio se anuncia en
  [release-v2.md](../../notes/release-v2.md).
- **Módulos:** vistos y comentarios son de `interactions` (decisión 2); la miniatura, de `media`.

## Lo que se encontró

- `interactions` tiene hoy `VideoFavoriteModel` y `VideoReactionModel`, y los casos de uso `FavoriteVideo` y
  `ReactToVideo` piden permiso con `can()`. Los vistos y los comentarios siguen ese patrón, también por un enlace (un
  `LinkGrant`).
- «Mis favoritos» filtra en SQL con `videos.infrastructure.access_filter`, mediante la excepción B-099. El filtro
  `seen` va en el repositorio de `videos`, que ya arma la consulta del listado.
- La miniatura se saca hoy en `media/infrastructure/video_transcoder.py` con `-ss 00:00:01` fijo (B-128), en
  `thumbnails/<id>/thumbnail.jpg`.
- `events.md` ya reserva `jobs.media.thumbnail.extract` y `jobs.media.thumbnail.normalize`, y los eventos
  `media.thumbnail.updated` y `media.thumbnail.failed`, todavía sin campos.
- El documento de requisitos de V2 no está en el repo: RF-02, RNF-02, RF-06.2 y RNF-11 se citan por id.

## Fase A: vistos

- [x] Dominio y tabla `video_views` en `interactions`: usuario, clip, `seen`, `first_seen_at`, `last_seen_at`,
  `view_count`, `last_origin`, `last_device`, con una fila única por usuario y clip. Migración con `downgrade`.
- [x] Casos de uso:
  - registrar una visualización (con «ver», y sin efecto para los anónimos);
  - marcar y desmarcar;
  - marcar varios, con una lista o «todos».
  - Dos visualizaciones a la vez no deben perder ninguna: se usa un upsert.
- [x] Rutas `POST /videos/{id}/views`, `PUT`/`DELETE /videos/{id}/seen`, `POST /videos/seen` y
  `POST /links/{code}/views`.
- [x] `seen` y `seen_at` en `GET /videos`, `GET /videos/{id}` y «Mis favoritos»; filtro `?seen=` en el SQL del
  listado.
- [x] Tests:
  - de los casos de uso;
  - contra la base: el upsert y el filtro con la paginación;
  - HTTP: 401, 403/404, 422 y el origen `link`.
- [x] `api.md`, `release-v2.md`, `AGENTS.md` de `interactions` y `videos`.

Cómo quedó la fase A:
- `seen_at` (cuándo pasó a visto la última vez, por una visualización o a mano) se añadió a la tabla: sin él, «marcar
  a mano» no tendría fecha, porque no toca `first_seen_at` ni `last_seen_at`.
- `TrackViews` no importa `videos`: recibe un `ClipLookup` montado en `wiring.py`, sin excepción nueva para eso.
- El router sin prefijo de `interactions` se llama ahora `unprefixed_router` (antes `links_router`), porque lleva
  también las rutas `/videos/...` de los vistos.

## Fase B: comentarios

- [x] Dominio y tabla `video_comments`: id, clip, autor, `parent_id` (sin usar), texto, `created_at`, `edited_at`,
  `deleted_at` y `deleted_by`. Migración con `downgrade`.
- [x] Casos de uso con los permisos de la decisión 34: comentar, editar, borrar y listar.
- [x] Ajuste `max_comment_length` (2000) en `InteractionsSettings`.
- [x] Rutas:
  - `GET`/`POST /videos/{id}/comments`;
  - `PATCH`/`DELETE /videos/{id}/comments/{comment_id}`;
  - `GET`/`POST /links/{code}/comments`.
- [x] `comment_count` en el listado y en el detalle, en la misma consulta.
- [x] Pantalla «Comentarios» (admins) con búsqueda y «Borrar».
- [x] Tests de los casos de uso, contra la base, HTTP y de la pantalla. `api.md`, `backoffice.md`, `release-v2.md`,
  README (ajuste) y `AGENTS.md` de `interactions`.

Cómo quedó la fase B:
- Cada comentario trae `can_edit` y `can_delete` para quien llama, y `author` con su `username`, para que el
  frontend no tenga que deducir los permisos.
- Editar y borrar van solo por `/videos/{id}/comments/{comment_id}`; por un enlace solo se lee y se comenta, como
  dice el plan.
- La pantalla enseña al admin también el texto de los comentarios eliminados, para moderar; la API no lo da.
- Borrar un usuario borra sus comentarios, como sus favoritos y reacciones.

## Fase C: miniatura

- [x] Ajustes en `media`: instante por defecto (0 s) y tamaño máximo de una imagen subida (5 MB).
- [x] El procesado normal usa el instante por defecto, con un test de regresión de B-128 (un clip de 1 s).
- [x] Estado de la miniatura en el clip: `thumbnail_status` y `thumbnail_error`, con su migración.
- [x] `PUT /videos/{id}/thumbnail` (JSON o multipart) y `DELETE /videos/{id}/thumbnail`, para el dueño y los admins.
  La imagen subida se guarda aparte, sin tocar la miniatura actual.
- [x] Flujo «cambio de miniatura» en el orquestador, con los trabajos `jobs.media.thumbnail.extract` (FFmpeg en
  `at_seconds`) y `jobs.media.thumbnail.normalize` (FFmpeg a JPEG de 1280 px de ancho como mucho, sin metadatos). Al
  final, la nueva miniatura sustituye a la anterior y se emiten `media.thumbnail.updated` o `media.thumbnail.failed`.
  Gana el último cambio pedido.
- [x] Tests:
  - de los casos de uso y del flujo, con fakes;
  - del transcoder con FFmpeg real: un instante con decimales, y una imagen con EXIF que sale sin él;
  - HTTP: 202, 403, 413, 415 y 422.
- [x] `api.md`, `events.md` (campos de los trabajos y eventos), README (ajustes), `release-v2.md` y `AGENTS.md` de
  `media`. B-128 se cierra en el backlog.

Cómo quedó la fase C:
- Un flujo por petición (`media.thumbnail.change`) con un solo paso, que manda `extract` o `normalize` según la
  petición. Gana la última: cada petición lleva un `request_id`, y solo el último del clip se pone en su sitio.
- Columnas nuevas en `videos`: `thumbnail_status`, `thumbnail_error`, `thumbnail_request_id` y `thumbnail_version`.
  La versión va en `thumbnail_url` (`?v=`), por la respuesta a mitad de trabajo.
- `media.thumbnail.requested` es un evento nuevo, el que arranca el flujo; `updated` y `failed` se emiten sin
  consumidor todavía.
- Un instante se mantiene dentro del clip (`frame_instant`): el por defecto puede ser más largo que un clip corto, y
  FFmpeg no encuentra fotograma en el final exacto.
- El tipo de una imagen se decide por sus primeros bytes y ffprobe lo vuelve a comprobar en el worker; el tipo que
  declara el cliente no se mira.

## Cómo se verá

- **Tests** con fakes y contra la base, como los enlaces.
- **En el stack de desarrollo** (`./run up`), con `curl` y un usuario de prueba:
  - vistos: ver un clip, comprobar `seen` y el filtro `?seen=false`, desmarcar y marcar todos;
  - comentarios: comentar, editar, borrar como dueño y como admin; un comentario de un clip bloqueado da 403.
    La pantalla, por la API de Mateu.
  - miniatura: un clip real `ready`. Se elige un instante y luego se sube una foto con EXIF; la miniatura cambia y
    sale sin EXIF. Un clip de 1 s se procesa sin fallar.
- La miniatura necesita el worker en marcha (`./run up` lo arranca).
- Los usuarios, clips y datos de prueba se borran al acabar.

## Preguntas abiertas

Nada: todo lo preguntado al escribir el plan está respondido en *El encargo*.

## Fuera de este plan

- Comentarios anidados: solo queda la columna `parent_id`.
- Un historial de cada visualización: se descartó al preguntar.
- Deduplicar vistos y reasignar comentarios al fusionar cuentas (decisión 40), y exportarlos (decisión 39).
- Sugerencias de tags (B-072), clipeadores (B-073) y reacciones con emoji libre (B-075).
- Cambiar las miniaturas que ya existen al nuevo instante por defecto.

## Cómo quedó

- **Fase A, vistos (B-070):** tabla `video_views`, rutas de la decisión 33 y `seen`/`seen_at` con el filtro `?seen=`.
  Se añadió `seen_at` para marcar a mano con fecha.
- **Fase B, comentarios (B-071):** tabla `video_comments`, rutas, `comment_count` en la consulta y la pantalla
  «Comentarios». Cada comentario trae `can_edit` y `can_delete`.
- **Fase C, miniatura (B-074, B-128):** `PUT`/`DELETE /videos/{id}/thumbnail`, el flujo `media.thumbnail.change`, el
  estado en el detalle y la sección «Miniaturas» de Configuración. El procesado usa el instante por defecto, 0 s.
- Lo aprendido está en los `AGENTS.md` de `interactions` y `media`, en [api.md](../../notes/api.md) y en
  [events.md](../../notes/events.md).

## Al terminar

La MR de la última fase pasa las conclusiones a las notas, mueve este fichero a `docs/plans/archive/` y deja el estado
en `HECHO`.
