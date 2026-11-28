# API: inventario de endpoints

Fuente de verdad: los routers en `app/modules/*/entrypoints/` y la documentación OpenAPI
generada en `/docs`. Este inventario refleja el código de la rama `develop`.

Niveles de acceso:

- **Público**: sin token.
- **Opcional**: sin token funciona; con token válido amplía la visibilidad (vídeos `is_registered_only`).
- **Auth**: cualquier usuario autenticado y activo.
- **Admin** / **Super admin**: `require_admin` / `require_super_admin` (rango mínimo). Fuera de `accounts` y `admin`, sus equivalentes de `app/shared/wiring.py`: `require_admin_actor` / `require_super_admin_actor`.

Si la API se sirve con `APP_ROOT_PATH` (p. ej. `/api` detrás de Nginx), todas las rutas cuelgan de ese prefijo.

## Módulo dueño de cada grupo de rutas

| Rutas | Módulo | Fichero |
| --- | --- | --- |
| `/auth/*` | `accounts` | `accounts/entrypoints/auth_routes.py` |
| `/users/*` | `accounts` | `accounts/entrypoints/user_routes.py` |
| `/steam/*` | `steam` | `steam/entrypoints/routes.py` |
| `/videos` (listar, subir), `/videos/{id}` (ver, editar, borrar) | `videos` | `videos/entrypoints/routes.py` |
| `/videos/{id}/download`, `/stream`, `/thumbnail`, `/processing/retry`; `/clip/*` | `media` | `media/entrypoints/routes.py` |
| `/category/*` | `catalog` | `catalog/entrypoints/catalog_routes.py` |
| `/tags/*` | `catalog` | `catalog/entrypoints/tag_routes.py` |
| `/interactions/*` | `interactions` | `interactions/entrypoints/interactions_routes.py` |
| `/admin/*` | `admin` | `admin/entrypoints/routes.py` |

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
| GET | `/auth/oidc/callback` | Público | Callback del proveedor; abre una sesión sin «Recuérdame» que espera canje y redirige 303 al frontend con `code` (de un solo uso, 1 min) y `return_to` en la query, o con `error=oidc_login_failed`. Ningún token en la URL ni cookie. 403 JSON si el usuario está inactivo. |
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
| POST | `/videos` | Auth | multipart: `file`, `title`, `description?`, `is_registered_only`, `edited`, `source_created_at?`, `category_ids[]`, `tag_ids[]`. Cabecera opcional `Idempotency-Key`. 201 con estado `pending`. Límites en Configuración › Subidas: 400 `Video type is not allowed`, 400 `{message: "Video file is too small", size_bytes, limit_bytes}`, 400 `Video duration is too short` / `is too long`, 413 si es demasiado grande. Máximo de etiquetas en Configuración › Vídeos (422). |
| GET | `/videos` | Opcional | Filtros: `title`, `category_ids`, `tag_ids`, `owner_id`, `created_date` / `created_from` / `created_to` (`dd/mm/aaaa`), `edited`, `sort_by` (`created_at`, `source_created_at`, `updated_at`, `title`, `favorite_count`, `duration_seconds`), `sort_direction` (`asc`/`desc`), `limit` 1..100 (20), `offset`. |
| GET | `/videos/{video_id}` | Opcional | Incluye `is_owner`, `can_edit`, `can_delete`, `is_favorite`, `reactions`. |
| PATCH | `/videos/{video_id}` | Auth | Propietario, admin o super_admin. |
| DELETE | `/videos/{video_id}` | Auth | Propietario o super_admin. 204. |
| GET | `/videos/{video_id}/download` | Opcional | Original como `application/octet-stream`. |
| GET | `/videos/{video_id}/stream` | Opcional | `variant_type` (`low_h264` por defecto, `original_h264`, `original`). 409 si no está `ready` (salvo `original`). |
| GET | `/videos/{video_id}/thumbnail` | Opcional | JPEG. |
| POST | `/videos/{video_id}/processing/retry` | Super admin | Solo vídeos `failed`: 409 `Video processing is already complete` si está `ready` y `Video processing is still in progress` si está `pending` o `processing` (1.8a). Arranca el flujo de procesado otra vez. |
| GET | `/clip/{video_id}` | Opcional | Mejor variante H.264 disponible (enlace para compartir). |
| GET | `/clip/{video_id}/h264` | Opcional | Siempre `low_h264` (usado en Discord). |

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
| GET | `/interactions/me/video-favorites` | Auth | Paginado. |
| GET | `/interactions/videos/{video_id}/reactions` | Opcional | Conteos por tipo. |
| POST | `/interactions/videos/{video_id}/reactions` | Auth | 409 al superar el máximo de reacciones (configuración «Interacciones», por defecto 2); el `detail` dice el límite. |
| DELETE | `/interactions/videos/{video_id}/reactions` | Auth | 204. |

## Admin (`/admin`)

| Método | Ruta | Acceso | Notas |
| --- | --- | --- | --- |
| GET | `/admin/dashboard` | Admin | Resumen de vídeos, trabajos y servicios. Desde el 1.8b, sin RQ y con los mismos campos: `queuedJobs` son las órdenes pendientes en NATS (0 si no responde), `activeJobs` los clips en `processing` y `failedJobs` los flujos de procesado muertos; el servicio «Worker» cuenta los supervisores con latido y «Redis» es un ping. |
| GET | `/admin/config` | Admin | Solo los campos de `SAFE_CONFIG_FIELDS`. |
| GET | `/admin/videos` | Admin | Filtros `status`, `title`, `owner_id`, `owner`, `visibility` (`public`/`registered`), orden, `limit` (50). |
| GET | `/admin/videos/{video_id}` | Admin | Detalle operativo (variantes, errores, eventos). |
| POST | `/admin/videos/{video_id}/processing/retry` | Super admin | Auditado. Mismas reglas que `/videos/{id}/processing/retry`. |
| DELETE | `/admin/videos/{video_id}` | Super admin | Auditado. |
| GET | `/admin/worker/events` | Admin | `worker_events` filtrables. |
| GET | `/admin/worker/logs` | Admin | Vista tipo consola de `worker_events`. |
| GET | `/admin/users` | Admin | Con conteo de vídeos. |
| GET | `/admin/users/{user_id}` | Admin | |
| PATCH | `/admin/users/{user_id}` | Super admin | |
| GET | `/admin/audit` | Admin | `admin_audit_entries`. Desde el 1.3c-4 lee con `AuditTrail` (misma respuesta). |

`/admin/queue/*` (listar, reencolar, borrar y vaciar los fallidos de RQ) se retiró con RQ en el 1.8b: responde 404.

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
| 503 | OIDC desactivado o mal configurado. La subida ya no da 503: el procesado lo arranca el outbox (1.8a). |

Los errores se devuelven con el formato estándar de FastAPI (`{"detail": ...}`); no hay aún un payload
unificado con `code`/`request_id` (backlog B-018).
