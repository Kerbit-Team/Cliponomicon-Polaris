# API: inventario de endpoints

Fuente de verdad: los routers en `app/modules/*/entrypoints/` y la documentación OpenAPI
generada en `/docs`. Este inventario refleja el código de la rama `develop`.

Niveles de acceso:

- **Público**: sin token.
- **Opcional**: sin token funciona; con token válido, la ACL decide con las reglas de ese usuario y de los registrados (B-068).
- **Auth**: cualquier usuario autenticado y activo.
- **Admin** / **Super admin**: `require_admin` / `require_super_admin` (rango mínimo). Fuera de `accounts`, sus equivalentes de `app/shared/wiring.py`: `require_admin_actor` / `require_super_admin_actor`.

Si la API se sirve con `APP_ROOT_PATH` (p. ej. `/api` detrás de Nginx), todas las rutas cuelgan de ese prefijo.

## Módulo dueño de cada grupo de rutas

| Rutas | Módulo | Fichero |
| --- | --- | --- |
| `/auth/*` | `accounts` | `accounts/entrypoints/auth_routes.py` |
| `/users/*` | `accounts` | `accounts/entrypoints/user_routes.py` |
| `/steam/*` | `steam` | `steam/entrypoints/routes.py` |
| `/videos` (listar, subir), `/videos/{id}` (ver, editar, borrar), `/videos/{id}/processing/retry` | `videos` | `videos/entrypoints/routes.py` |
| `/videos/{id}/download`, `/stream`, `/thumbnail`; `/clip/*` | `media` | `media/entrypoints/routes.py` |
| `/category/*` | `catalog` | `catalog/entrypoints/catalog_routes.py` |
| `/tags/*` | `catalog` | `catalog/entrypoints/tag_routes.py` |
| `/interactions/*` | `interactions` | `interactions/entrypoints/interactions_routes.py` |
| `/interactions/me/video-favorites` | `videos` | `videos/entrypoints/routes.py` (`favorites_router`) |
| `/videos/{id}/links`, `/me/links` | `videos` | `videos/entrypoints/link_routes.py` |
| `/links/{code}` | `videos` | `videos/entrypoints/routes.py` |
| `/links/{code}/stream`, `/thumbnail`, `/download`, `/clip` | `media` | `media/entrypoints/routes.py` |
| `/links/{code}/favorite`, `/links/{code}/reactions`, `/links/{code}/views`, `/links/{code}/comments` | `interactions` | `interactions/entrypoints/interactions_routes.py` (`unprefixed_router`) |
| `/videos/{id}/views`, `/videos/{id}/seen`, `/videos/seen`, `/videos/{id}/comments` | `interactions` | `interactions/entrypoints/interactions_routes.py` (`unprefixed_router`) |
| `/clippers/*`, `/me/clipper/*` | `clippers` | `clippers/entrypoints/routes.py` |
| `/carousel` | `videos` (los clips los elige `discovery`) | `videos/entrypoints/routes.py` |
| `/share/*` | `notifications` | `notifications/entrypoints/share_routes.py` |

En el OpenAPI, el enum de roles se llama `Role` desde el paso 0.6 (antes `UserRole`); los valores no cambian.

## General

| Método | Ruta | Acceso | Notas |
| --- | --- | --- | --- |
| GET | `/health` | Público | `{"status":"ok"}` |
| GET | `/version` | Público | `APP_VERSION` (constante de `config/settings.py`) |

## Auth (`/auth`)

| Método | Ruta | Acceso | Notas |
| --- | --- | --- | --- |
| POST | `/auth/login` | Público | JSON o form `username`/`password`/`remember_me` (por defecto `false`). Abre una sesión y devuelve access token y usuario. Solo cuentas locales. El refresh token va en la cookie o en el cuerpo, según «Entrega del refresh token». |
| POST | `/auth/refresh` | Público | Refresh token en la cookie o en el cuerpo `{"refresh_token": ...}` (opcional; si viene, manda el cuerpo) → par nuevo. El token usado deja de valer: sirve una vez más durante el margen (30 s) y, si llega después, se revoca la sesión. 401 `Could not refresh credentials` y cookie borrada si no vale. |
| GET | `/auth/sessions` | Auth | Tus sesiones abiertas, la más usada primero: `id`, `client` (`api`, `backoffice`), `user_agent`, `remember`, `created_at`, `last_used_at`, `expires_at` y `current` (la de este token de acceso) (1.9c). |
| DELETE | `/auth/sessions/{session_id}` | Auth | Cierra una sesión tuya. 204; 404 si no es tuya o ya está cerrada (1.9c). |
| DELETE | `/auth/sessions` | Auth | Cierra todas tus sesiones; con `?keep_current=true`, todas menos la actual. 204 (1.9c). |
| POST | `/auth/logout` | Público | Refresh token en la cookie o en el cuerpo. Revoca su sesión y borra la cookie. Siempre 204. El access token vale hasta que caduca. |
| POST | `/auth/register` | Admin | Crea usuario según `can_create_user_with_role`. 409 si el username existe. |
| GET | `/auth/me` | Auth | Usuario actual. |
| GET | `/auth/oidc/authorize` | Público | `return_to` opcional. Devuelve `authorization_url` y `state`. 503 si OIDC desactivado. |
| GET | `/auth/oidc/callback` | Público | Callback del proveedor; abre una sesión sin «Recuérdame» que espera canje y redirige 303 al frontend con `code` (de un solo uso, 1 min) y `return_to` en la query, o con `error` (`inactive_user` si la cuenta está desactivada, `oidc_login_failed` si falla otra cosa) y `return_to`. Ningún token en la URL ni cookie. |
| POST | `/auth/oidc/exchange` | Público | `{code}` del redirect → como `/auth/login` (access token, usuario y refresh token en la cookie o en el cuerpo). El código vale una vez: si vuelve, 401 y se cierra la sesión. 401 `Invalid or expired code`; 503 si OIDC desactivado. |
| POST | `/auth/oidc/callback` | Público | `{code, state}` con el código del proveedor (el cliente lo recibe directamente) → como `/auth/login`. |

**Refresh token (1.9a, B-067).** Opaco, `<id de sesión>.<secreto>`; la API solo guarda el hash del secreto en
`auth_sessions`. Configuración › Sesión decide:
- la entrega: `cookie` (por defecto) o `body`. En modo `cookie`, `refresh_token` llega `null` en el cuerpo. La cookie
  `refresh_token` es `httpOnly`, `SameSite=Strict`, `Path=/auth`, `Secure` si la petición llega por HTTPS, y lleva el
  dominio de «Dominio de la cookie» si hay uno. Sin «Recuérdame» no tiene fecha: se borra al cerrar el navegador;
- la duración: sin «Recuérdame», 12 h desde el login; con él, 30 días desde el último uso; nunca más de 90 días
  desde el login.

Los refresh tokens JWT de antes del 1.9a dan 401.

Desde el 1.9c el token de acceso lleva `sid`, el id de su sesión: así `GET /auth/sessions` marca la actual. La API no lo
comprueba en cada petición, así que tras cerrar una sesión su token de acceso vale hasta que caduca. Un token sin `sid`
(emitido antes) no tiene sesión actual.

## Users (`/users`)

| Método | Ruta | Acceso | Notas |
| --- | --- | --- | --- |
| GET | `/users` | Admin | Usuarios visibles por rango. Las reglas viven en `accounts/application/user_management.py` (las mismas que el backoffice). |
| GET | `/users/{user_id}` | Auth | Con permiso (uno mismo o rango inferior). |
| PATCH | `/users/{user_id}` | Auth | username, display_name, bio, role, is_active (no sobre uno mismo para role/is_active). |
| PATCH | `/users/{user_id}/password` | Auth | Para uno mismo exige la contraseña actual. 204. Cierra las sesiones del usuario; al cambiar la propia, menos la de esta petición (1.9c). |
| GET | `/users/{user_id}/sessions` | Auth | Sesiones abiertas de un usuario que gestionas (o las tuyas), como `GET /auth/sessions` sin `current`. 403/404 como el resto de `/users` (1.9c). |
| DELETE | `/users/{user_id}/sessions` | Auth | Cierra todas sus sesiones, de la API y del backoffice. Queda en la auditoría. 204 (1.9c). |
| PUT | `/users/{user_id}/avatar` | Auth | Máx. 2 MB. |
| GET | `/users/{user_id}/avatar` | Auth | |
| DELETE | `/users/{user_id}/avatar` | Auth | |
| DELETE | `/users/{user_id}` | Auth | Con permiso; nunca un super_admin. 204. |

Desde el 1.3c-1 se auditan (tabla `admin_audit_entries`): los cambios de `PATCH /users/{id}`, el borrado, la contraseña que un admin
pone a otro y el alta de `POST /auth/register`. El contrato HTTP no cambia.

Desde el 1.3c-2 también se auditan `POST /videos/{id}/processing/retry` (`video.processing.retry`, con éxito o fallo) y el
borrado de un clip ajeno por un super admin (`video.delete`). Las respuestas no cambian.

## Steam (`/steam`)

| Método | Ruta | Acceso | Notas |
| --- | --- | --- | --- |
| GET | `/steam/users/{steam_id_or_vanity}/games` | Público | SteamID64, vanity o URL de perfil. `include_played_free_games`, `language`. Persiste juegos en `steam_games`. |

## Vídeos

| Método | Ruta | Acceso | Notas |
| --- | --- | --- | --- |
| POST | `/videos` | Auth | multipart: `file`, `title`, `description?`, `access_rules?`, `edited`, `source_created_at?`, `category_ids[]`, `tag_ids[]`. Cabecera opcional `Idempotency-Key`: 409 mientras la primera petición sigue en curso, 15 minutos como mucho. 201 con estado `pending`. Límites en Configuración › Subidas: 400 `Video type is not allowed`, 400 `{message: "Video file is too small", size_bytes, limit_bytes}`, 400 `Video duration is too short` / `is too long`, 413 si es demasiado grande. Máximo de etiquetas en Configuración › Vídeos (422). `access_rules`: lista JSON de `{subject, user_id?, effect, action}`, guardada con el clip; 422 si no es válida, repite sujeto y acción o nombra un usuario que no existe. 422 `Unknown categories or tags`, con `category_ids` y `tag_ids` (los que no existen), antes de guardar nada (B-004). |
| GET | `/videos` | Opcional | Filtros: `title`, `category_ids`, `tag_ids`, `owner_id`, `created_date` / `created_from` / `created_to` (`dd/mm/aaaa`), `edited`, `sort_by` (`created_at`, `source_created_at`, `updated_at`, `title`, `favorite_count`, `duration_seconds`), `sort_direction` (`asc`/`desc`), `seen` (`true`/`false`, vistos o no por quien llama; sin sesión, 401), `limit` 1..100 (20), `offset`. Cada clip lleva `seen`, `seen_at` y `comment_count` como en el detalle. |
| GET | `/videos/{video_id}` | Opcional | Incluye `is_owner`, `can_edit`, `can_delete`, `is_favorite`, `reactions`, `seen` y `seen_at` (B-070; `null` sin sesión), `comment_count` (B-071: comentarios sin borrar), y `thumbnail_status` (`ready`, `pending` mientras hay un cambio en curso, `failed` si falló el último) con `thumbnail_error` (motivo corto en castellano). `thumbnail_url` lleva `?v=<n>`, que sube con cada cambio de miniatura (B-074). |
| POST | `/videos/{video_id}/views` | Opcional | Ha empezado la reproducción (B-070). `{origin, device?}`: `origin` de `carousel`, `direct`, `search`, `external`, `link`, `other`; `device` hasta 50 caracteres. Necesita «ver» (403). 204; sin sesión no guarda nada. Marca el clip visto, suma una visualización y guarda el último origen y dispositivo. |
| PUT · DELETE | `/videos/{video_id}/seen` | Auth | Marca o desmarca a mano. Marcar necesita «ver» y no suma visualización; desmarcar conserva las fechas y el contador. 204. |
| GET | `/videos/{video_id}/comments` | Opcional | Comentarios (B-071), del más antiguo al más nuevo, paginados (`limit` 1..100, 20; `offset`; `total`). Necesita «ver» (403). Cada uno: `id`, `video_id`, `author` (`id`, `username`), `text` (`null` si está borrado), `created_at`, `edited_at`, `deleted`, `deleted_at`, `can_edit`, `can_delete` (para quien llama). Los borrados siguen en su sitio. |
| POST | `/videos/{video_id}/comments` | Auth | `{text}`: de 1 al máximo de Configuración › Interacciones (2000) caracteres, sin contar los espacios de los extremos, que se quitan; si no, 422. Necesita «interactuar» (403). 201 con el comentario. |
| PATCH | `/videos/{video_id}/comments/{comment_id}` | Auth | `{text}`, mismas reglas. Solo su autor (403) y con «interactuar»; un comentario borrado no se edita. Guarda `edited_at`. 404 `Comment not found` si no es de ese clip. |
| DELETE | `/videos/{video_id}/comments/{comment_id}` | Auth | Borrado lógico. Su autor (sin mirar la ACL), el dueño del clip o un admin; otro, 403. 204; borrarlo otra vez no cambia nada. El de un admin sobre un comentario y un clip ajenos queda en la auditoría. |
| POST | `/videos/seen` | Auth | Marca varios: `{video_ids: [...]}` (hasta 1000) o `{all: true}` (todos los que puede ver ahora). Responde `{marked, skipped}`; `skipped` cuenta los que no existen o no puede ver. 422 si llegan los dos o ninguno. |
| PATCH | `/videos/{video_id}` | Auth | Propietario, admin o super_admin. 422 `Unknown categories or tags`, con `category_ids` y `tag_ids` (los que no existen); el clip no cambia (B-004). |
| DELETE | `/videos/{video_id}` | Auth | Propietario o super_admin. 204. |
| GET | `/videos/{video_id}/download` | Opcional | Original como `application/octet-stream`. |
| GET | `/videos/{video_id}/stream` | Opcional | `variant_type` (`low_h264` por defecto, `original_h264`, `original`). 409 si no está `ready` (salvo `original`). |
| GET | `/videos/{video_id}/thumbnail` | Opcional | JPEG. Admite `?v=` (lo lleva `thumbnail_url`) y lo ignora. |
| PUT | `/videos/{video_id}/thumbnail` | Auth | Cambia la miniatura (B-074): JSON `{at_seconds}` (un fotograma, con decimales, de 0 a la duración) o multipart con el campo `image` (JPEG, PNG o WebP, por sus primeros bytes; hasta el máximo de Configuración › Miniaturas, 5 MB). Dueño o admin (403); el clip tiene que estar `ready` (409). 202 `{request_id, thumbnail_status: "pending"}`: lo hace el worker, y la anterior se sirve hasta que la nueva está lista. Gana el último cambio pedido. 413 si la imagen es demasiado grande, 415 si no es una imagen admitida o el cuerpo no es JSON ni multipart, 422 si `at_seconds` o `image` faltan o no valen. Auditado si es un admin sobre un clip ajeno. |
| DELETE | `/videos/{video_id}/thumbnail` | Auth | Vuelve a la de por defecto: el fotograma del instante de Configuración › Miniaturas (0 s). Mismas reglas; 202. |
| POST | `/videos/{video_id}/processing/retry` | Super admin | Solo vídeos `failed`: 409 `Video processing is already complete` si está `ready` y `Video processing is still in progress` si está `pending` o `processing` (1.8a). Arranca el flujo de procesado otra vez. |
| GET | `/videos/{video_id}/access-rules` | Auth | Reglas de la ACL del clip (B-068). Dueño, admin o super_admin; otro usuario, 403. Cada una: `id`, `subject` (`anonymous`, `registered`, `user`), `user_id`, `effect` (`allow`, `block`), `action` (`view`, `download`, `interact`, `embed`), `created_by`, `created_at`. |
| POST | `/videos/{video_id}/access-rules` | Auth | Añade una regla `{subject, user_id?, effect, action}` al clip. 201. 409 si ese sujeto ya tiene regla para esa acción; 422 si `user_id` falta, sobra o no es un usuario. Auditada si no es el dueño. |
| DELETE | `/videos/{video_id}/access-rules/{rule_id}` | Auth | 204. 404 si la regla no es de ese clip. |
| POST | `/videos/{video_id}/links` | Auth | Crea un enlace temporal (B-069) `{audience, actions, expires_in_hours?}`. Dueño, admin o super_admin; otro usuario, 403. `audience`: `anyone` o `registered`. `actions`: de `view`, `download`, `interact`, `embed`, sin repetir y siempre con `view`. `expires_in_hours`: de 1 al máximo de Configuración › Acceso (30 días); sin él, el valor por defecto (7 días). 201 con el enlace y su `code` (22 caracteres), **la única vez que se ve**. 422 si algo no cumple. Auditado si no es el dueño. |
| GET | `/videos/{video_id}/links` | Auth | Enlaces del clip, el más nuevo primero, también caducados y revocados. Mismos permisos. Cada uno: `id`, `video_id`, `code` (siempre `null`), `code_prefix` (sus 6 primeros caracteres), `audience`, `actions`, `status` (`active`, `expired`, `revoked`), `expires_at`, `revoked_at`, `uses`, `last_used_at`, `created_by`, `created_at`. |
| DELETE | `/videos/{video_id}/links/{link_id}` | Auth | Revoca el enlace: 204 y sigue en las listas, marcado. Revocarlo otra vez no cambia la fecha. 404 si el enlace no es de ese clip. |
| GET | `/me/links` | Auth | Enlaces que creó quien llama, el más nuevo primero. Paginado (`limit`, `offset`), con `total`. |
| GET | `/clip/{video_id}` | Opcional | Mejor variante H.264 disponible (enlace para compartir). |
| GET | `/clip/{video_id}/h264` | Opcional | Siempre `low_h264`. Discord ya no lo usa: enlaza `/share/{id}` (B-079). |

## Enlaces temporales (`/links/{code}`)

Quien recibe un enlace (B-069, decisión 28b). El enlace manda sobre la ACL del clip: abre un clip que las reglas
ocultan, pero solo con las acciones que da. **Cualquier fallo responde lo mismo, `404 {"detail": "Link not found"}`**:
código inexistente, caducado o revocado, clip borrado, enlace solo para registrados sin sesión, o acción que el enlace
no da. Así no se sabe si el clip existe.

| Método | Ruta | Auth | Notas |
| --- | --- | --- | --- |
| GET | `/links/{code}` | Opcional | El clip, con los campos de `GET /videos/{id}` más `link_actions` y `link_expires_at`. Necesita «ver». Cada apertura con éxito suma un uso. |
| GET | `/links/{code}/stream` | Opcional | Como `/videos/{id}/stream`, con `variant_type`. Necesita «ver». No suma uso. |
| GET | `/links/{code}/thumbnail` | Opcional | Necesita «ver». No suma uso. |
| GET | `/links/{code}/download` | Opcional | El original. Necesita «descargar». No suma uso. |
| GET | `/links/{code}/clip` | Opcional | El MP4 solo, como `/clip/{id}`, para Discord o un reproductor. Necesita «incrustar». No suma uso. |
| POST · DELETE | `/links/{code}/favorite` | Auth | Necesita «interactuar». 204. Sin sesión, 401 antes de mirar el enlace. El favorito sale en «Mis favoritos» solo mientras la ACL deje ver el clip. |
| POST · DELETE | `/links/{code}/reactions` | Auth | Como `/interactions/videos/{id}/reactions`; necesita «interactuar». 409 al pasar el máximo de reacciones. |
| GET | `/links/{code}/comments` | Opcional | Como `/videos/{id}/comments`; necesita «ver». |
| POST | `/links/{code}/comments` | Auth | Como `POST /videos/{id}/comments`; necesita «interactuar». Sin sesión, 401 antes de mirar el enlace. Editar y borrar van por `/videos/{id}/comments/{comment_id}`. |
| POST | `/links/{code}/views` | Opcional | Como `/videos/{id}/views`, con `{device?}` y origen `link`. Necesita «ver». 204; sin sesión no guarda nada. No suma uso al enlace. |

## Categorías (`/category`)

| Método | Ruta | Acceso | Notas |
| --- | --- | --- | --- |
| GET | `/category` | Público | Lista; búsqueda por nombre. |
| POST | `/category` | Admin | Categoría custom con thumbnails opcionales. |
| PATCH | `/category/{category_id}` | Admin | |
| DELETE | `/category/{category_id}` | Admin | Elimina también las asignaciones. |
| GET | `/category/steam/search` | Admin | Búsqueda en SteamGridDB. |
| GET | `/category/steam/games/{game_id}/grids` | Admin | Grids paginados (`dimensions`, `limit`, `offset`). |
| POST | `/category/steam/import` | Admin | Por `steam_appid` o `steamgriddb_game_id`, con thumbnails elegidos opcionales. Upsert. |

## Tags (`/tags`)

| Método | Ruta | Acceso | Notas |
| --- | --- | --- | --- |
| GET | `/tags` | Público | Filtros `id`, `name`. |
| GET | `/tags/{tag_id}` | Público | |
| POST | `/tags` | Auth | |
| PATCH | `/tags/{tag_id}` | Auth | |
| DELETE | `/tags/{tag_id}` | Admin | |

## Interacciones (`/interactions`)

| Método | Ruta | Acceso | Notas |
| --- | --- | --- | --- |
| POST | `/interactions/videos/{video_id}/favorite` | Auth | 204. |
| DELETE | `/interactions/videos/{video_id}/favorite` | Auth | 204. |
| GET | `/interactions/me/video-favorites` | Auth | Paginado. Cada clip lleva `seen`, `seen_at` y `comment_count`. |
| GET | `/interactions/videos/{video_id}/reactions` | Opcional | Conteos por tipo. |
| POST | `/interactions/videos/{video_id}/reactions` | Auth | 409 al superar el máximo de reacciones (configuración «Interacciones», por defecto 2); el `detail` dice el límite. |
| DELETE | `/interactions/videos/{video_id}/reactions` | Auth | 204. |

## Carrusel (`/carousel`, B-078)

| Método | Ruta | Acceso | Notas |
| --- | --- | --- | --- |
| GET | `/carousel` | Opcional | El carrusel del día: `{date, items}`. `date` es el día local (zona de Configuración › Orquestación, Europe/Madrid por defecto) e `items`, hasta 5 clips como en `/videos` (con `seen` y `seen_at` si hay sesión), en el orden elegido. Sin paginación. |

- Cada día a las 00:00 se eligen al azar hasta 5 clips `ready` que puede ver un visitante sin cuenta. Con menos, salen
  los que haya; sin ninguno, `items` va vacío (decisión 37).
- Al leer se quitan los que ya no son públicos, se han borrado o una regla oculta a ese usuario. No se eligen otros
  hasta el día siguiente.
- Si se pierde la selección guardada, se elige otra; puede cambiar a mitad del día. Sin Redis, la elección sale de la
  fecha: es la misma todo el día.

## Compartir (`/share`, decisión 43, B-079)

Es lo que Discord y otros sitios despliegan como tarjeta. Las tres rutas van sin sesión y no la leen aunque llegue:
cuentan solo los permisos de un visitante sin cuenta.

| Método | Ruta | Acceso | Notas |
| --- | --- | --- | --- |
| GET | `/share/{video_id}` | Pública | HTML con etiquetas Open Graph. Siempre 200, `Cache-Control: no-store`. |
| GET | `/share/{video_id}/video.mp4` | Pública | El mp4 H.264 de la tarjeta (`original_h264`, si no `low_h264`), `inline`. 404 si el clip no tiene tarjeta. |
| GET | `/share/{video_id}/thumbnail.jpg` | Pública | La miniatura de la tarjeta. 404 si el clip no tiene tarjeta o no tiene miniatura. |

- **Tarjeta completa** solo para un clip `ready` que un anónimo puede ver e insertar (`embed`): `og:title`,
  `og:description` («Clip de <usuario>»), `og:video` con su tipo y tamaño, y `og:image` si hay miniatura.
- **Si no**, sale una tarjeta genérica, «Clip privado», sin título ni ficheros. Es igual para un clip que no existe,
  así que la página no dice si existe.
- **Las URLs** de las etiquetas salen de Configuración › Discord › «URL pública de la API», o de la petición si está vacía.
- **Redirección:** con «Página de un clip en el frontend» (con `{id}`) puesta, la página manda a las personas allí con
  un `meta refresh`; los robots se quedan con las etiquetas. Vacía, muestra solo un enlace sin destino.

## Clipeadores (`/clippers`, B-073)

Un clipeador es un usuario con algún clip procesado (`ready`) que puede ver un visitante sin cuenta. Solo cuentan esos
clips, así que un perfil nunca deja ver clips ocultos. Los números se recalculan en segundo plano: al terminar el
procesado de un clip, al editarlo o borrarlo y al cambiar una regla de la ACL, y cada noche (decisión 35).

| Método | Ruta | Acceso | Notas |
| --- | --- | --- | --- |
| GET | `/clippers` | Libre | Paginado (`limit` 1–100, 20 por defecto; `offset`), con `total`. Primero los que más clips tienen y después por nombre de usuario. `?q=` busca en el nombre de usuario y en el visible. |
| GET | `/clippers/{user_id}` | Libre | Un perfil; 404 si ese usuario no es clipeador ahora. |
| GET | `/clippers/{user_id}/avatar` | Libre | El avatar, solo mientras es un clipeador visible; si no, o sin avatar, 404. Los demás avatares siguen en `/users/{id}/avatar`, con sesión. |
| PUT | `/me/clipper/star-clip` | Auth | `{video_id}`: el clip estrella. Tiene que ser propio, `ready` y visible para un anónimo (422); 404 si no existe. 204. |
| DELETE | `/me/clipper/star-clip` | Auth | Quita el clip estrella. 204. |

Cada clipeador trae:
- `user_id`, `username`, `display_name` y `avatar_url` (`/clippers/{id}/avatar`, o `null` sin avatar);
- `clip_count` y `last_clip_at` (fecha del clip público más reciente);
- `star_category`: `{id, name}` de la categoría con más clips; en un empate, la del clip más reciente. `null` si ningún
  clip tiene categoría;
- `star_clip`: `{id, title, thumbnail_url}` o `null`. Si la ACL lo oculta, no sale, pero la elección se guarda y vuelve
  si se hace público otra vez. Si se borra, queda vacío.

Los clips de un clipeador se listan con `GET /videos?owner_id=`.

## Admin (`/admin`), retirado

El router `/admin/*` se retiró en el 1.10: todas sus rutas responden 404. Lo que hacía está en el backoffice: «Estado»
(`dashboard`), «Vídeos» (listar, detalle, reprocesar y borrar), «Usuarios» y «Auditoría». `/admin/config`,
`worker/events` y `worker/logs` no tienen sustituto (la tabla `worker_events` se borró con B-134). Para la API, las rutas de siempre: `/videos`, `/users` y
`/videos/{id}/processing/retry`.

## Errores habituales

| Código | Cuándo |
| --- | --- |
| 400 | Payload inválido, tipo de vídeo no permitido, vídeo demasiado pequeño, corto o largo, `Idempotency-Key` vacía, `state` OIDC inválido o dominio de retorno no permitido. |
| 401 | Falta token, token inválido/caducado, usuario inexistente o inactivo (en rutas protegidas). |
| 403 | Sin permiso; usuario inactivo en login. |
| 404 | Recurso inexistente o fichero no disponible. |
| 409 | Conflicto de idempotencia, límite de reacciones, username duplicado, vídeo no `ready`, reprocesar un vídeo que no está `failed`. |
| 413 | Vídeo o avatar demasiado grande (`detail` incluye tamaño y límite en vídeos). |
| 422 | Validación de FastAPI/Pydantic, `sort_by`/`sort_direction` inválidos. |
| 503 | OIDC desactivado o mal configurado. Modo mantenimiento (B-080): cualquier ruta salvo `/health` y `/version`, con `{"detail": "En mantenimiento"}` y `Retry-After: 60`. La subida ya no da 503: el procesado lo arranca el outbox (1.8a). |

Los errores se devuelven con el formato estándar de FastAPI (`{"detail": ...}`); no hay aún un payload
unificado con `code`/`request_id` (backlog B-018).
