# Arquitectura

## Visión general

Este documento describe la arquitectura **actual** (rama `develop`). Los cambios previstos están en
`.agents/backlog.md`, y lo que falta por decidir, en la sección [Cosas a decidir](#cosas-a-decidir).
Los flujos detallados en Mermaid están en [Flujos actuales](#flujos-actuales).

- `api` y `worker` usan la misma imagen (`Dockerfile`, Python 3.12 slim + FFmpeg) y deben montar
  el **mismo volumen** de vídeos (`VIDEO_STORAGE_PATH`, por defecto `/app/storage/videos`).
- Al arrancar, `api` ejecuta `alembic upgrade head` y después Uvicorn. Si no hay `super_admin`, avisa en los logs
  y arranca igual; se crea con `app create-superuser` (ver [Comando `app`](#comando-app)).
- El backoffice (Mateu) lo sirve la propia `api` en `/backoffice`; no hay contenedor aparte. El viejo (React, `backoffice/`)
  se borró el 2026-11-25.

## Estructura del código

```text
run.py                       app = create_app()
config/settings.py           Settings (pydantic-settings), lee .env; instancia global `settings`
app/
  bootstrap/
    app_factory.py           FastAPI, CORS, middleware de logging/request_id, /health, /version, routers
    cli.py                   Comando de consola `app` (`python -m app`): generate-key y órdenes de los módulos
    backoffice/              Backoffice Mateu bajo /backoffice: shell.py (menú) y mount.py (add_mateu, identidad, login)
    settings_sections.py     Lista de las secciones de configuración de todos los módulos
    container.py, extension.py, routes.py   (vacíos)
  modules/
    accounts/  (antes auth + users) domain (User, roles, permisos), application (login, register,
               oidc_login, password_hasher, superuser, overview), entrypoints (auth_routes: /auth/*,
               user_routes: /users/*, cli: órdenes de consola, backoffice: vistas Mateu, backoffice_auth: login),
               infrastructure (jwt, keycloak, modelo, mapper, repositorio)
    catalog/   domain (VideoCategory, VideoTag, puertos), infrastructure (tablas video_categories y
               video_tags), entrypoints (catalog_routes: /category/*, tag_routes: /tags/*)
    interactions/ domain (VideoFavorite, VideoReaction, InteractionRepository), application (FavoriteVideo,
               ReactToVideo), infrastructure (tablas video_favorites y video_reactions), entrypoints (/interactions/*),
               public (InteractionsSettings)
    settings/  configuración persistida: domain (SettingsSection, valores, cambios, puertos), application
               (SectionRegistry, SettingsStore, UpdateSettings, RestoreSetting), infrastructure (tablas
               setting_values y setting_changes, cifrado Fernet), entrypoints (backoffice: formulario e historial
               generados por sección), public (SettingsSection, Field, SecretStr, read_settings, register_sections)
    media/     domain (variantes, errores y estado de procesado, puertos de almacenamiento, FFmpeg y cola),
               application (ProcessVideo), infrastructure (tablas video_variants y video_processing_errors,
               LocalVideoStorage, FfmpegVideoTranscoder, cola RQ, aviso a Discord), entrypoints (ficheros:
               /videos/{id}/download|stream|thumbnail, /clip/*, /videos/{id}/processing/retry)
    videos/    domain, application (casos de uso), entrypoints (/videos/*); conserva las tablas de
               asignación clip↔categoría y clip↔tag, y las columnas de procesado de `videos`
    steam/     domain (SteamGame), application (upsert), entrypoints (juegos públicos de un perfil)
    admin/     entrypoints + infrastructure (read model); la cola RQ y `worker_events` viven en media desde el 1.3c-3
  shared/
    domain/actor.py          Actor (id, rol), Role y rangos de rol
    domain/audit.py          Puerto AuditLog y AuditEntry (quién hizo qué)
    wiring.py                get_idempotency_repository, get_audit_log; puerto de identidad (get_current_actor y variantes)
    infrastructure/
      audit.py               AuditEntryModel (tabla admin_audit_entries) y SqlAlchemyAuditLog
      db/                    Base declarativa, engine, SessionLocal, get_db
      idempotency.py         Modelo + repositorio de Idempotency-Key
      logging.py             contextvars, filtros (contexto, redacción de secretos), formato pretty/json
      jaimito_logging.py     Mensajes "estilo Jaimito" del worker
      providers/
        steam/               SteamClient (Web API), SteamGridDbClient
  workers/video_processing.py  main() del worker RQ y process_video_job(); usa media
migrations/versions/         Alembic (MySQL)
```

### Capas por módulo

| Capa | Responsabilidad | Depende de |
| --- | --- | --- |
| `domain` | Entidades (dataclasses), enums, reglas puras (`can_edit_video`, `can_manage_user`…), puertos `ABC` | nada del framework |
| `application` | Casos de uso con `execute(...)`, comandos/queries como dataclasses frozen, errores de aplicación | `domain` |
| `entrypoints` | Routers, schemas Pydantic, normalización de entrada, mapeo error→HTTP | `application`, `wiring` |
| `infrastructure` | Modelos SQLAlchemy, mappers, repositorios, clientes HTTP, cola RQ | `domain` |
| `wiring.py` | Fábricas `get_*` para `Depends` (punto de sustitución en tests) | todas |

Desviaciones a tener en cuenta:

- `admin` no tiene `domain/` ni `application/`: las rutas usan directamente `AdminReadModel`,
  `AdminEventRecorder` y `AdminQueueInspector` de `infrastructure/`, y en algunos casos los
  casos de uso/puertos de `videos`, `media` y `accounts`. Sigue con `User` (no con `Actor`); se retira en el 1.10.
- Algunas rutas resuelven lógica que podría ser caso de uso y por eso hacen ellas el `commit`: idempotencia
  y compensación de la subida en `videos/entrypoints/routes.py`, categorías y tags en `catalog`, usuarios en
  `accounts/entrypoints/user_routes.py`, reintento en `media/entrypoints/routes.py`; el refresh token vive en
  `accounts/entrypoints/auth_routes.py`.
- Fuera de `accounts` y `admin`, la identidad llega como `Actor` (id, rol) desde `app/shared/wiring.py`; ver
  [Autenticación y autorización](#autenticación-y-autorización).
- Cruces entre módulos que siguen ahí (hallazgos de la fase 0, todos en el backlog):
  - `media` escribe las columnas de procesado de `videos` (B-101) y `interactions`, su `favorite_count` (B-098);
  - «Mis favoritos» cruza tablas de `interactions` y `videos` (B-099);
  - `videos` lee el nombre del dueño de la tabla `users` (B-104).
- `steam` es usado desde `catalog/entrypoints/catalog_routes.py` (SteamGridDB) vía `steam/wiring.py`.

## Autenticación y autorización

- **JWT HS256** firmado con `SECRET_KEY` (`python-jose`).
  - Access token: `sub`, `username`, `role`, `type=access`, caduca a los minutos de Configuración › Sesión (15 por defecto).
  - Refresh token: `sub`, `type=refresh`, caduca a los días de Configuración › Sesión (7 por defecto). Sin estado en servidor:
    no hay revocación ni rotación con lista negra.
- `get_current_user` / `get_optional_current_user` (`accounts/wiring.py`) decodifican, cargan el usuario y
  rechazan inexistentes o inactivos. Rellenan el contexto de logging y `request.state.authenticated_user`.
- `require_admin` / `require_super_admin` = `require_role_at_least(role)`. Las usan `accounts` y `admin`.
- Identidad para el resto de módulos (paso 0.6):
  - `Actor(id, role)` y `Role` viven en `app/shared/domain/actor.py`. `UserRole` es otro nombre de `Role`.
  - Las rutas de `videos`, `media`, `catalog` e `interactions` usan `get_current_actor`, `get_optional_current_actor`,
    `require_admin_actor` y `require_super_admin_actor` de `app/shared/wiring.py`.
  - `shared` solo declara esas dependencias (el puerto). `accounts` las implementa (`get_current_actor_from_user`, a partir
    de `get_current_user`) y `app.bootstrap` las conecta con `app.dependency_overrides` al crear la app.
  - Los tests que simulan `get_current_user` siguen valiendo, porque la implementación pasa por ahí.
- Roles con rango: `user`(1) < `admin`(2) < `super_admin`(3).
  - `can_create_user_with_role`: super_admin crea admin/user, admin crea user; nadie crea super_admin.
  - `can_manage_user`: solo se gestiona a rangos estrictamente inferiores (más uno mismo, con límites).
- Login local: solo usuarios con `auth_provider=local`; contraseñas con bcrypt.
- **OIDC (Keycloak)** cuando está activado en Configuración › Inicio de sesión OIDC (`OidcSettings`; los nombres de abajo son sus campos):
  1. `GET /auth/oidc/authorize?return_to=...` → genera `state` (JWT firmado, aud `oidc-login`, 10 min,
     con `frontend_origin` validado contra `allowed_frontend_domains` o, en su defecto, los orígenes de CORS).
  2. El proveedor redirige a `redirect_uri` (`GET /auth/oidc/callback`).
  3. La API canjea el `code`, busca usuario por `oidc_subject` o lo crea (username derivado de email/nombre,
     rol `default_role` (`user` o `admin`), o `admin` si pertenece a `admin_group` **solo al crearse**).
  4. Redirige 303 a `<frontend_origin><frontend_callback_path>?access_token=...&refresh_token=...`.
  - Existe también `POST /auth/oidc/callback` para que un cliente canjee el `code` por JSON.
  - No hay enlace entre cuenta local y OIDC (backlog B-019).

## Vídeos

### Visibilidad y permisos (`videos/domain/video.py`)

- Ver: público si `is_registered_only=false`; si es `true`, cualquier usuario autenticado.
- Editar metadata: propietario, admin o super_admin.
- Borrar: propietario o super_admin.
- Favorito/reacción: autenticado y con permiso de ver. Máximo de tipos distintos configurable en el backoffice (sección «Interacciones», por defecto 2).

### Flujo de subida (`POST /videos`)

1. Normaliza título/descr./tags y calcula hash de la petición (metadata + contenido del fichero).
2. Si llega `Idempotency-Key`: busca/crea registro (`scope=videos.upload`, usuario, key).
   Repetición completada → devuelve la respuesta guardada; payload distinto o en curso → 409.
3. `UploadVideo`: genera UUID, `LocalVideoStorage.save_original` valida MIME, tamaño (en streaming por
   chunks de 1 MiB) y duración (ffprobe), y guarda en `originals/<id>/original.<ext>`.
4. Crea la fila `videos` con `processing_status=pending` y hace `commit`; si falla, `rollback` y borra el original.
5. Encola en RQ con job id `video-processing-<id>` (idempotente: no reencola si ya está en cola/activo).
   Si Redis falla → borra el vídeo (con su `commit`) y los ficheros y responde 503.
6. Responde 201 sin esperar al procesado.

### Flujo de procesado (worker)

1. `main()`: conecta a Redis, registra eventos de arranque y **reconcilia**: reencola todos los vídeos
   `pending` existentes. Después `Worker([queue]).work()`.
2. `process_video_job(video_id)` → `ProcessVideo.execute` (`media`, con `MediaProcessingRepository` y una
   `SqlAlchemyUnitOfWork`; cada cambio de estado se guarda con su propio `commit`):
   - `mark_processing` → `FfmpegVideoTranscoder.transcode`:
     - ffprobe de origen (dimensiones, códec, duración, fecha de creación de metadatos).
     - Ajusta a la relación de aspecto más cercana (4:3, 16:9, 21:9) con scale+pad.
     - Genera `original_h264.mp4` (solo si el origen es AV1), `low_h264.mp4` (≤720p) y `thumbnail.jpg`,
       primero en `processing_tmp/<id>/` y luego los mueve a `variants/<id>/` y `thumbnails/<id>/`.
   - Éxito → `mark_processed` (`ready`, variantes, dimensiones, `source_created_at` de los metadatos del fichero si existe; si no, conserva el enviado al subir).
   - Error → `mark_failed` (`failed`) + fila en `video_processing_errors`; se relanza para que RQ
     reintente las veces de Configuración › Procesado.
3. Si queda `ready` y no es `is_registered_only`, notifica a Discord (opcional, fallos no bloqueantes).
4. Cada paso se persiste en `worker_events` para el backoffice.

Reintento manual (super_admin): `POST /videos/{id}/processing/retry` (módulo `media`) o `/admin/videos/{id}/processing/retry`
→ solo si no está `ready`; borra salidas, deja `pending`, hace `commit` y reencola con `force=True`.

### Entrega de ficheros

Rutas del módulo `media` (`media/entrypoints/routes.py`); comprueban el permiso de ver con `GetVideo` de `videos`.

- `/videos/{id}/download`: original como adjunto.
- `/videos/{id}/stream?variant_type=`: `low_h264` por defecto; `original` sirve el original sin exigir `ready`.
- `/clip/{id}`: prefiere `original_h264`, cae a `low_h264`. `/clip/{id}/h264`: siempre `low_h264`
  (es la URL que se publica en Discord).
- `/videos/{id}/thumbnail`: JPEG.
- Se sirven con `FileResponse` desde el proceso de la API (sin X-Accel/CDN).

### Almacenamiento en disco

```text
$VIDEO_STORAGE_PATH/
  originals/<video_id>/original.mp4|webm
  variants/<video_id>/original_h264.mp4, low_h264.mp4
  thumbnails/<video_id>/thumbnail.jpg
  processing_tmp/<video_id>/          (temporal durante el transcode)
```

Avatares de usuario e imágenes de categorías se guardan como BLOB en MySQL.

### Transacciones (unidad de trabajo, paso 0.7)

- Puerto `UnitOfWork` (`app/shared/domain/unit_of_work.py`) con `commit()` y `rollback()`; adaptador `SqlAlchemyUnitOfWork`
  y `get_unit_of_work` en `app/shared/wiring.py`. Comparte la sesión de la petición con los repositorios.
- Los repositorios no hacen `commit`: usan `flush_changes` (flush + expirar), que mantiene los valores que pone la base
  (`updated_at`, valores por defecto) y deja los errores de integridad dentro del repositorio.
- Guarda quien orquesta: el caso de uso o, si no hay, la ruta (categorías, tags, usuarios, reintento). Lo irreversible va después:

```mermaid
sequenceDiagram
    participant R as Ruta
    participant UC as Caso de uso
    participant Repo as Repositorio
    participant UoW as UnitOfWork
    participant Ext as Ficheros / cola
    R->>UC: execute()
    UC->>Repo: create / update (flush)
    UC->>UoW: commit()
    UC-->>R: resultado
    R->>Ext: encolar, borrar ficheros
    Note over UC,UoW: si algo falla antes del commit, no se guarda nada
```

- Procesado en el worker: tres `commit` (procesando, listo o fallido), para que el estado «procesando» se vea mientras FFmpeg trabaja.
- Excepciones que guardan por su cuenta: idempotencia (reserva la clave al momento), auditoría del router `admin` (debe quedar
  aunque la operación falle).

### Auditoría (paso 1.3c-1)

- Puerto `AuditLog` en `app/shared/domain/audit.py`; adaptador `SqlAlchemyAuditLog` en `app/shared/infrastructure/audit.py`,
  que escribe en la tabla `admin_audit_entries` (mantiene el nombre; sin migración). `get_audit_log` en `app/shared/wiring.py`.
- A diferencia del router `admin`, no hace `commit` propio: el caso de uso lo registra antes de su `commit()`, así que la
  entrada solo existe si el cambio se guardó.
- Lo usan los casos de uso de cuentas (`accounts/application/user_management.py` y `RegisterUser` con `actor`), tanto desde
  `/users` y `/auth/register` como desde el backoffice. Acciones: `user.create`, `user.update` (con los valores antes y después),
  `user.delete` y `user.password.set` (solo cuando un admin pone la contraseña de otro; nunca se guarda la contraseña).
- `AdminAuditEntryModel` de `admin` es ahora otro nombre de `AuditEntryModel`, para no tocar el router `admin` ni `migrations/env.py`.
- Fechas (1.5d, B-125): `created_at` de la auditoría y de `worker_events` es `DATETIME(6)` en MySQL/MariaDB
  (`PreciseDateTime` de `app/shared/infrastructure/db/types.py`) y lo pone el código con `utc_now()`, sin valor por defecto
  en la base. Así las acciones del mismo segundo conservan su orden.
- Más acciones auditadas: `video.processing.retry` y `video.delete` (1.3c-2); `queue.job.requeue`, `queue.job.delete` y
  `queue.failed_jobs.clear` (1.3c-3). Las de cola y reprocesado se auditan también cuando fallan.
- Lectura (1.3c-4): puerto `AuditTrail` (`list` con filtros y página, `get`) y adaptador `SqlAlchemyAuditTrail` en los mismos
  ficheros; `get_audit_trail` y `open_audit_trail` en `app/shared/wiring.py`. Lo usan la pantalla «Auditoría»
  (`app/shared/entrypoints/audit_backoffice.py`) y `/admin/audit`.

## Eventos y outbox (paso 1.5a)

- `app/shared/domain/events.py`:
  - `DomainEvent`: base Pydantic; cada evento declara `event_type`, `module` y `data_version`, y sus campos son el `data`.
    Los eventos de un módulo van en su `domain/events.py` y se exportan en su `public.py`.
  - `Envelope`: sobre CloudEvents 1.0 con `dataversion`, `correlationid`, `causationid` y `actorid` (decisión 9).
  - `RecordsEvents`: mixin de entidad con `record_event` y `pull_events`. Los eventos viven en la instancia, no en un campo
    de la dataclass, así que no cuentan en `==` ni se copian.
- Unidad de trabajo (decisión 12): el caso de uso llama a `unit_of_work.track(entidad)`; en `commit()`,
  `SqlAlchemyUnitOfWork` recoge los eventos, los envuelve y los escribe en `outbox` en la misma transacción. Si el commit
  falla, los eventos vuelven a la entidad.
- De dónde salen los datos del sobre (`app/shared/infrastructure/messaging/context.py`, decisión 14):
  - `correlationid`: el del mensaje que se está consumiendo (`handling_message`), o el `request_id` de la petición, o uno nuevo;
  - `causationid`: el id del mensaje que se está consumiendo, o nada;
  - `actorid`: el usuario de la petición. Desde el 1.5d sale de `RequestUser` (`app/shared/infrastructure/logging.py`): el
    middleware abre uno por petición (`open_request_user`) y lo rellenan `set_user_id` y compañía, que llama la autenticación
    (y `backoffice_actor()` mediante `remember_actor`). Es un objeto compartido porque FastAPI ejecuta las dependencias y
    rutas síncronas en otro hilo con una copia del contexto; el filtro de logs lee de él lo mismo (B-126). Fuera de una
    petición no hay actor.
- Tablas de `shared` (migración `bd3b6d9e417e`):
  - `outbox`: `sequence` (orden de publicación; un número porque las fechas de MySQL no tienen fracciones), `message_id`,
    `module`, `message_type`, `subject`, `envelope` (JSON), `created_at`, `published_at`, `attempts` y `last_error`;
  - `processed_messages` (decisión 13): clave `consumer` + `message_id`. `SqlAlchemyProcessedMessages.first_time` lo apunta en
    la sesión del consumidor; si dos procesos lo apuntan a la vez, la clave rechaza el segundo y el reintento lo salta.
- Eventos emitidos: `videos.clip.created` (`UploadVideo`) y `videos.clip.deleted` (`DeleteVideo` y la compensación de la
  subida cuando falla la cola). Aún nadie los publica ni consume (1.5c y 1.6).

## Orquestador (paso 1.6a)

- Módulo `orchestration` (dueño de `flows` y `flow_steps`). Como el resto, solo usa el `public.py` de otros módulos.
- Flujos en código (`app/modules/orchestration/flows/__init__.py`, `FLOWS`): `FlowDefinition` con el evento que lo arranca
  (`trigger`), qué datos coge del evento (`context`; None = no es para este flujo) y sus pasos (`StepDefinition`: nombre y
  la orden que manda). Los pasos van uno detrás de otro.
- Órdenes: `JobOrder` en `app/shared/domain/events.py` (`job_type` `<módulo>.<entidad>.<acción>`, subject
  `cliponomicon.jobs.<job_type>`), con el mismo sobre que los eventos.
- Resultado de un trabajo: `worker.job.succeeded` y `worker.job.failed` (`app/shared/domain/jobs.py`), con el id de la orden
  (`job_id`) y, si falla, el error y si es permanente. Los escribe el ejecutor de trabajos.
- Motor (`application/engine.py`, `Orchestrator`):
  - un evento que arranca un flujo crea el flujo y manda la primera orden en la misma transacción (puerto `Outbox` de
    `shared`, que deja elegir el id de la orden y pasar la correlación del flujo y la causa);
  - un éxito marca el paso y manda la siguiente orden, o cierra el flujo como completado;
  - un fallo temporal deja el paso esperando (1, 5 y 15 min; luego se repite la última espera); agotados los reintentos, o
    con un error permanente, el paso y el flujo quedan muertos;
  - un resultado de una orden vieja (un reintento la adelantó) se ignora;
  - `tick()`: manda los reintentos que tocan y da por fallido (temporal) un paso enviado sin respuesta tras
    `step_timeout_minutes`.
- Proceso (`infrastructure/service.py`): una sola instancia activa (candado `orchestrator`), consumidor duradero
  `orchestrator` sobre `cliponomicon.events.>`; cada evento se apunta en `processed_messages` en la misma transacción que su
  efecto y se confirma después del commit; si falla, se deshace todo y se pide de nuevo a los 5 s. Tras cada lectura (hasta
  1 s de espera), `tick()`. Orden `app worker orchestrator`, servicio `orchestrator` del compose de desarrollo.
- Ajustes «Orquestación» (`OrchestrationSettings` en su `public.py`): reintentos (3), tres esperas (1, 5 y 15 min), tiempo sin
  respuesta (60 min) y días que se guardan los flujos muertos y los terminados (30; la purga llega en el 1.6c).
- Flujos declarados: `orchestration.flows.purge` (lo lanza el scheduler) y `videos.clip.deletion` (`flows/clip_deletion.py`): al borrar un clip (`videos.clip.deleted`), media
  borra sus ficheros (`jobs.media.files.delete`). `DeleteVideo` ya no borra ficheros.

## Scheduler (paso 1.6c)

- Dentro del orquestador (decisión 21): solo el activo, el que tiene el candado, lanza tareas, así que ninguna se ejecuta
  dos veces. Una tarea programada arranca un flujo normal, con sus reintentos y muertos.
- Declaración en código, junto a los flujos (`app/modules/orchestration/flows/__init__.py`, `SCHEDULES`):
  `ScheduleDefinition` con nombre, título, flujo, cron por defecto y qué hacer si se perdió la hora (`MissedRun`:
  `run_on_start` o `skip`).
- Tabla `schedules` (una fila por tarea): el cron vigente, la opción de hora perdida, la próxima y la última ejecución y el
  flujo que lanzó (su resultado es el estado de ese flujo). La fila se crea la primera vez que el orquestador la ve.
- Cron con `cronsim` (sin dependencias), leído en la zona horaria del ajuste «Zona horaria de las tareas programadas»
  (Orquestación, UTC por defecto). Las fechas se guardan en UTC. Una hora que no existe ese día por el cambio de hora se
  ejecuta en el salto.
- Al tomar el relevo (`sync`): las tareas nuevas se guardan; una hora vencida hace más de un minuto se lanza una vez
  (`run_on_start`), aunque se perdieran varias, o se salta a la siguiente (`skip`). Después, cada vuelta del orquestador
  lanza las tareas que tocan, en la misma transacción que mueve su próxima hora.
- Un cambio de zona horaria se aplica desde la siguiente ejecución de cada tarea.
- Primera tarea: `orchestration.flows.purge`, cada día a las 03:30, «lanzar al iniciar». Su flujo manda la orden
  `orchestration.flows.purge`, que borra los flujos terminados (completados, cancelados y descartados) por su fecha de fin
  y los muertos por su última actualización, según los días de Orquestación (0: no se borran).

## Supervisor (paso 1.7a)

- `app worker` (sin pieza) es el rol `worker` entero (decisión 7). `app worker relay`, `orchestrator` y `jobs` siguen, para
  depurar.
- `app/shared/infrastructure/workers/supervisor.py`, `Supervisor`: arranca las piezas ligeras como hilos (relay y
  orquestador, sobre un mismo bus y candado; si hay varios contenedores, sus candados eligen uno activo de cada) y mantiene
  la cuadrilla de procesos de trabajo. Cada segundo sustituye a los hijos muertos y decide el tamaño de la cuadrilla (ver
  «Escalado»). Una pieza que termina sola se vuelve a arrancar a los 5 s.
- Cuadrilla: puerto `WorkerPool` (`app/shared/domain/workers.py`), adaptador `ProcessWorkerPool` (`multiprocessing`,
  arranque `spawn`) y doble `FakeWorkerPool`. Cada hijo ejecuta `run_job_runner_child` (`app/bootstrap/workers.py`): un
  `JobRunner` con su propia conexión a NATS y a MySQL, un trabajo cada vez, con prioridad baja (`nice`). Al encoger se van
  los más nuevos, después de terminar su trabajo.
- Apagado (SIGTERM o Ctrl+C):
  1. los hijos dejan de pedir trabajos y terminan el que llevan, hasta «Espera del apagado» (5 min);
  2. a los que siguen se les manda SIGTERM: el trabajo en curso se corta con `JobAborted`, vuelve a la cola (`nak`) y el
     hijo termina; el que no termina en 10 s se mata;
  3. después paran el orquestador y el relay, el último, para que publique los resultados que quedan.
- Los hijos ignoran Ctrl+C (llega a todo el grupo de procesos); el supervisor es quien lo gestiona.
- Ajustes «Supervisor» (`SupervisorSettings` en `app/bootstrap/workers.py`): mínimo (1) y máximo de procesos (0 =
  automático, núcleos − 1), minutos sin trabajo antes de quitar uno (2), tope de memoria (85 %), espera entre cambios
  (15 s), espera del apagado (5 min) y `nice` (10).
- Escalado (paso 1.7b, decisión 20). `ScalingPolicy` (`app/shared/domain/workers.py`) es una función pura con reloj
  inyectable. Cada ronda recibe el estado (`CrewState`): procesos, procesos ocupados, trabajos sin repartir, memoria y núcleos.
  1. Fuera del mínimo o del máximo se corrige al momento.
  2. Como mucho un cambio cada «Espera entre cambios».
  3. Uno más si hay trabajos esperando, cabe y la memoria está por debajo del tope (si no se puede leer, no frena).
  4. Uno menos tras «Minutos sin trabajo» sin nada esperando y con algún proceso de este contenedor libre; el siguiente
     espera otro periodo entero.
  5. Sin respuesta de NATS solo se aplican el mínimo y el máximo.
- Trabajos sin repartir: `EventBus.backlog(stream, consumer)` → `Backlog(waiting, in_flight)` (en JetStream,
  `num_pending` y `num_ack_pending` del consumidor `jobs`). Es la cola de toda la instancia: varios contenedores ven la misma.
- Procesos ocupados: cada hijo tiene una marca compartida (`multiprocessing.Value`) que el `JobRunner` enciende mientras
  ejecuta un trabajo (`on_busy`).
- Recursos: `ContainerResources` (`app/shared/infrastructure/workers/resources.py`) lee los límites del contenedor (cgroup v2,
  luego v1) y, si no hay, los de la máquina (`/proc/meminfo`, afinidad de CPU). La caché de ficheros que el kernel puede
  soltar no cuenta como memoria usada. Sin `psutil`.
- `max_ack_pending` del consumidor `jobs` = máximo de procesos (`max_jobs_in_flight`); lo pasan el supervisor y
  `app worker jobs`. Con varios contenedores comparten consumidor, así que el límite es el de un contenedor para toda la
  instancia.
- Eventos (decisión 15), escritos en el outbox con una transacción propia; si falla, solo queda un aviso en el log:
  `worker.started` (al arrancar, con los procesos iniciales), `worker.scaled` (cada cambio, con el motivo) y
  `worker.stopped` (tras el apagado). Cada supervisor se identifica con `node`: el hostname del contenedor y 6 caracteres
  aleatorios. El orquestador los recibe y, de momento, los ignora.
- Docker debe dar al contenedor más tiempo de parada que la espera del apagado (`stop_grace_period`).

## Acciones de las personas sobre flujos y tareas (paso 1.6d)

- El motor gana `cancel`, `retry` y `discard`; el scheduler, `reschedule` y `run_now`. Las pantallas los usan a través de
  `ManageFlows` y `ManageScheduledTasks` (`application/operations.py`), que auditan y guardan en la misma transacción.
- Cancelar: solo un flujo en curso. No se manda nada más y un resultado tardío se ignora; un trabajo que ya está en
  marcha no se interrumpe.
- Reintentar: solo un flujo muerto. Su paso muerto vuelve a empezar con todos los intentos y una orden nueva.
- Descartar: solo un flujo muerto. Queda cerrado y la purga lo olvida como a los terminados.
- La API escribe esas órdenes en el outbox, igual que el orquestador, y no habla con el bus.
- Candado de fila: el orquestador y las acciones leen el flujo con `SELECT … FOR UPDATE` (`get(lock=True)`,
  `find_by_job`, `due`), así que una persona y el orquestador nunca se pisan el mismo flujo.
- «Lanzar ahora» arranca el flujo de la tarea sin mover su próxima hora. Cambiar la programación recalcula la próxima
  hora desde ahora.

## Ejecutor de trabajos (paso 1.6b)

- `app/shared/infrastructure/messaging/jobs.py`, `JobRunner`; orden `app worker jobs`, servicio `jobs` del compose de
  desarrollo. Pueden correr varios: comparten el consumidor duradero `jobs` de la cola `JOBS` y cada uno toma un trabajo
  cada vez.
- Por cada orden: busca su manejador (las rutas de cada módulo, reunidas en `app/bootstrap/messaging.py`), valida los
  datos y la ejecuta. Mientras dura, avisa a NATS de que sigue con ella (`in_progress`) cada «Aviso de trabajo en marcha»
  (Mensajería, 30 s); el consumidor se crea con un `ack_wait` del triple.
- Resultado: escribe `worker.job.succeeded` o `worker.job.failed` en el outbox, junto con la nota en `processed_messages`,
  y después confirma la orden. No reintenta: los reintentos los decide el orquestador. Orden sin manejador o con datos
  no válidos: fallo permanente, sin ejecutar nada.
- Si el proceso muere a mitad, NATS vuelve a entregar la orden; si ya había apuntado el resultado, solo la confirma. Si
  muere entre el manejador y el resultado, el trabajo se repite (por eso los manejadores deben poder repetirse).
- El orquestador y el ejecutor también avisan al relay al escribir en el outbox, como la API, así que un flujo no
  espera a la revisión periódica del relay en cada salto.

## Relay del outbox (paso 1.5c)

- `OutboxRelay` (`app/shared/infrastructure/messaging/relay.py`):
  - publica las filas sin publicar por orden de `sequence`, de 100 en 100, y marca cada una (`published_at`, `attempts`)
    justo después de que NATS la confirme. Si el relay muere entre medias, la fila sale otra vez y NATS descarta la repetición
    por su id;
  - si una fila falla, apunta `attempts` y `last_error` y para la ronda ahí, para no adelantarla; la siguiente ronda la reintenta;
  - mientras publica un mensaje, `request_id` de los logs es su `correlationid` (decisión 14);
  - purga cada hora las filas publicadas y las de `processed_messages` más viejas que sus días (0 = nunca); las no publicadas
    nunca se borran solas (decisión 11c).
- Una sola instancia activa: la que tiene el candado `outbox-relay` (`DistributedLock`). Las demás esperan y lo piden cada
  `poll_seconds`; si la activa muere, MySQL suelta el candado y otra toma el relevo. Si la activa pierde el candado
  (`is_held()` falso), vuelve a esperar.
- Se despierta con el aviso `outbox` (`cliponomicon.signals.outbox`): `SqlAlchemyUnitOfWork` llama a
  `notify_outbox_written()` tras un commit con eventos, y `create_app` instala como aviso `signal_relay`
  (`app/bootstrap/messaging.py`). Sin aviso (otro proceso, NATS caído), revisa cada `poll_seconds`.
- Ajustes, sección «Mensajería» (`MessagingSettings` en `app/bootstrap/messaging.py`, porque `shared` no puede leer ajustes):
  revisión del outbox (5 s), días de mensajes publicados (7), días de mensajes procesados (14), días de eventos en NATS (7) y
  tamaños máximos de `EVENTS` y `JOBS` (1024 MB). `relay_config()` los traduce a `RelayConfig` en cada ronda; si cambian los
  límites, el relay actualiza los streams.
- Proceso: `app worker relay` (`app/bootstrap/worker_cli.py`), servicio `relay` del compose de desarrollo, hasta que el
  supervisor del 1.7 lo gestione. Para con SIGTERM o Ctrl+C.

## Bus de eventos (paso 1.5b)

- Puerto `EventBus` en `app/shared/domain/messaging.py`:
  - `ensure_streams(StreamLimits)`: crea `EVENTS` y `JOBS` o actualiza sus límites;
  - `publish(subject, envelope)`: lanza `PublishError` si el bus no lo confirma; un `envelope.id` repetido dentro de la
    ventana de duplicados se ignora;
  - `fetch(consumer, subject_filter)`: mensajes de un consumidor duradero (se crea la primera vez); cada `BusMessage`
    se confirma con `ack()` o se devuelve con `retry(delay)`;
  - `signal(name)` y `wait_for_signal(name, timeout)`: avisos ligeros fuera de los streams; si nadie escucha se pierden,
    así que solo sirven para adelantar algo que también revisa cada cierto tiempo (el relay).
- Streams (decisión 10): `EVENTS` (`cliponomicon.events.>`, por tiempo, 7 días por defecto; cada consumidor lee todo) y
  `JOBS` (`cliponomicon.jobs.>`, cola de trabajo: un consumidor por trabajo, se borra al confirmarlo). En disco, 1 réplica,
  deduplicación de 2 minutos y tope de tamaño. `StreamLimits` lo pasa quien arranca el bus: el relay, con los valores de la
  sección «Mensajería».
- Adaptador `JetStreamEventBus` (`app/shared/infrastructure/messaging/jetstream.py`, `nats-py`):
  - `nats-py` es asyncio y la app síncrona: el adaptador tiene su propio bucle en un hilo y una conexión por proceso;
  - la conexión se abre al primer uso; la primera tiene un plazo (≈3 s) para fallar rápido si NATS no está, y una vez abierta
    se reconecta sola;
  - un mensaje que no es un sobre válido se descarta (`term`) y se registra.
- `get_event_bus()` en `app/shared/wiring.py` (uno por proceso). Variable `NATS_URL` (por defecto `nats://nats:4222`).
- Lo usan el relay (publicar, streams, esperar el aviso) y la API (mandar el aviso). `signal()` no espera ni lanza
  errores, para que una petición nunca dependa de NATS.
- Contrato común en `tests/shared/bus_contract.py`, probado con `FakeEventBus` y con NATS real
  (`tests/integration/test_nats_event_bus.py`, variable `NATS_INTEGRATION_URL`).

## Candado distribuido (paso 1.4)

- Para que una pieza del rol `worker` (relay del outbox, orquestador, supervisor) tenga una sola instancia activa (decisión 11b).
  Aún no lo usa nadie; el primero será el relay (1.5).
- Puerto `DistributedLock` en `app/shared/domain/locks.py`: `acquire(name, wait_seconds=0)` devuelve un `LockHandle` o `None`.
  El handle tiene `release()`, sirve como `with` e `is_held()`, que el líder debe consultar cada cierto tiempo para saber si
  sigue siéndolo (p. ej. si MySQL se reinició).
- Adaptador `MySqlDistributedLock` (`app/shared/infrastructure/locks/mysql.py`), también válido para MariaDB: `GET_LOCK`,
  `RELEASE_LOCK` e `IS_USED_LOCK` sobre una conexión propia de un engine con `NullPool`. Si el proceso muere, la base cierra la
  conexión y suelta el candado. Los nombres llevan el prefijo `cliponomicon:` y se acortan con un hash si pasan de 64 caracteres.
- `get_distributed_lock()` en `app/shared/wiring.py` elige el adaptador por el motor de `DATABASE_URL`; PostgreSQL y SQLite dan
  `UnsupportedDatabaseError` hasta que exista su adaptador (B-096).
- Contrato común en `tests/shared/lock_contract.py`, probado con el doble (`FakeDistributedLock`) y con MySQL real
  (`tests/integration/test_mysql_distributed_lock.py`, variable `MYSQL_INTEGRATION_URL`).

## Backoffice (Mateu)

Lo sirve la propia API bajo `/backoffice`; cada módulo pone sus pantallas en `entrypoints/backoffice.py`.
Detalle, login y diagrama en `docs/notes/backoffice.md` › Cómo está hecho.

## Configuración persistida

Implementa la decisión 32 (paso 1.3a). Lo que el owner ajusta desde el backoffice vive en el módulo `settings`, no en el `.env`.

- **Secciones:** cada módulo declara la suya en su `public.py` como subclase de `SettingsSection` (Pydantic, inmutable):
  `section_key`, `section_title` y un campo por ajuste con `Field(default, ge/le, title, description)`; los secretos son
  `SecretStr | None`. `app/bootstrap/settings_sections.py` las lista y `create_app` las registra.
- **Leer:** `read_settings(InteractionsSettings).max_reactions_per_user`, en cada uso (no al importar ni en el constructor),
  para que el cambio se aplique sin reiniciar. El caso de uso recibe una función (`lambda: read_settings(...).campo`) desde `wiring.py`.
- **Almacén en memoria** (`SettingsStore`, uno por proceso): carga todo de `setting_values` la primera vez y cada 60 s;
  el proceso que guarda lo invalida al momento. Las lecturas no tocan MySQL. Si la carga falla, usa los valores por defecto,
  lo registra y reintenta a los 5 s. Un valor guardado que ya no es válido (p. ej. el límite cambió en el código) o un secreto
  que no se puede descifrar se ignoran con un aviso en el log y se usa el valor por defecto de ese campo.
- **Guardar** (`UpdateSettings`): valida la sección entera; solo registra lo que cambia; si el valor es el por defecto, borra
  la fila; cada cambio va a `setting_changes` con el autor (`sub` y nombre de la identidad del backoffice). Un secreto vacío
  significa «no cambiar». **Restaurar** (`RestoreSetting`) pone el valor de antes de un cambio y lo apunta como cambio nuevo.
- **Secretos:** Fernet con `ENCRYPTION_KEY` (distinta de `SECRET_KEY`). Sin llave, guardar un secreto da error claro; el resto
  de ajustes funciona igual. Ni el formulario ni el historial ni los logs muestran su valor.
- **Backoffice:** `settings/entrypoints/backoffice.py` genera, por sección, el formulario (`settings/<key>`) y el historial
  (`settings/<key>/history`, solo lectura), los dos con `@eyes_only(roles=["super_admin"])`. Etiqueta = `title`, ayuda =
  `description`. Tipos admitidos (`field_adapter`): `int`, `float`, `bool`, `str`, `X | None` (campo que puede quedar vacío),
  `list[str]` (caja de texto, un valor por línea), `Enum` (desplegable) y secretos. Otro tipo falla al arrancar.
- **Cómo llega a la infraestructura:** los adaptadores no leen la configuración; la reciben al construirse. El `wiring.py`
  del módulo hace `read_settings(...)` en cada `get_*` (una vez por petición) y les pasa los valores: `JwtService`
  (duraciones), `KeycloakOidcProvider` (la sección entera), `LocalVideoStorage` (`UploadSettings`), `RqVideoProcessingQueue`
  (reintentos y tiempo), `SteamClient`/`SteamGridDbClient` (clave y URL). El worker hace lo mismo con Discord y la cola.
- **CORS:** `app/bootstrap/cors.py` (`SettingsCORSMiddleware`) lee `CorsSettings` en cada petición y delega en el
  `CORSMiddleware` de Starlette, que guarda mientras los orígenes no cambien. Sin orígenes no añade cabeceras.
- **Secciones actuales** (`app/bootstrap/settings_sections.py`, en el orden del menú): `accounts` (Sesión, Inicio de sesión
  OIDC, CORS), `videos` (Vídeos), `media` (Subidas, Procesado, Aviso en Discord), `interactions` (Interacciones) y `steam`
  (Steam y SteamGridDB). En el `.env` (`config.settings.Settings`) solo queda arranque y conexión; `APP_NAME`,
  `APP_VERSION`, `JWT_ALGORITHM` y `VIDEO_PROCESSING_QUEUE_NAME` son constantes del mismo fichero.
- **Pendiente:** la señal de recarga por NATS (paso 1.5); hasta entonces, los otros procesos tardan hasta 60 s.

```mermaid
sequenceDiagram
    autonumber
    participant SA as super_admin
    participant BO as Formulario (backoffice)
    participant UC as UpdateSettings
    participant DB as MySQL (setting_values / setting_changes)
    participant ST as SettingsStore (memoria)
    participant API as Caso de uso (p. ej. ReactToVideo)
    SA->>BO: cambia un valor y pulsa Guardar
    BO->>UC: execute(sección, valores, autor)
    UC->>UC: valida con la clase Pydantic
    UC->>DB: guarda o borra el valor + fila de historial (commit)
    UC->>ST: invalidate()
    API->>ST: read_settings(Sección)
    ST->>DB: recarga (solo si está invalidado o han pasado 60 s)
    ST-->>API: sección con el valor nuevo
```

## Comando `app`

- `app/__main__.py` → `app/bootstrap/cli.py` (`argparse`). La imagen instala `/usr/local/bin/app`, que ejecuta `python -m app`.
- `generate-key` vive en `bootstrap` y no carga `config.settings`, para poder usarse antes de tener `.env`.
- Cada módulo registra sus órdenes desde su `entrypoints/cli.py` (hoy solo `accounts`: `create-superuser`, `reset-password`).
  Usan casos de uso normales (`CreateSuperuser`, `ResetPassword`) sobre una sesión propia que abre `accounts/wiring.py`
  (`open_console_commands`), porque fuera de una petición no hay `Depends`.
- El aviso de arranque sin `super_admin` es el `lifespan` de `app_factory.py` (`warn_if_no_superuser`); un error de base de
  datos ahí se registra y no impide arrancar.
- `reset-password` no revoca tokens todavía: no hay sesiones hasta el 1.9 (B-067).

## Modelo de datos

| Tabla | Contenido |
| --- | --- |
| `users` | Cuenta, rol, `auth_provider` (local/oidc), claims OIDC (`oidc_subject`, email, nombre, grupos JSON en texto), avatar BLOB, `last_login_at`. |
| `videos` | Metadata, propietario, `processing_status`, dimensiones, `aspect_ratio`, duración, `source_created_at`, `thumbnail_path`, `favorite_count` (denormalizado), `edited`/`edited_at`. |
| `video_variants` | Salidas FFmpeg por vídeo (tipo, códec, contenedor, dimensiones, tamaño, ruta relativa). |
| `video_processing_errors` | Un registro por intento fallido (attempt, tipo, mensaje, job_id, duración). |
| `video_categories` | `source` custom/steam, `steam_appid`, `steamgriddb_game_id`, URLs e imágenes vertical/horizontal. |
| `video_category_assignments`, `video_tag_assignments` | N:M vídeo↔categoría y vídeo↔tag. |
| `video_tags` | Tags por nombre. |
| `video_favorites` | Favoritos por usuario. |
| `video_reactions` | Reacciones (`reaction_type`), varias por usuario y vídeo hasta el límite. |
| `steam_games` | Caché de juegos Steam (appid, nombre). |
| `idempotency_records` | Idempotencia de subidas: scope+user+key únicos, hash, estado, respuesta guardada. |
| `worker_events` | Eventos operativos del worker y backoffice (tipo, nivel, video_id, job_id, metadata JSON). |
| `admin_audit_entries` | Auditoría de acciones administrativas (actor, acción, entidad, resultado, metadata). |
| `setting_values` | Ajustes cambiados respecto al valor por defecto: (`section`, `key`) → `value` JSON `{"v": ...}`, `encrypted`, quién y cuándo. |
| `setting_changes` | Historial de ajustes: antes y después (NULL = por defecto; cifrados si son secretos), autor, `restored_from_id`, `changed_at` con microsegundos. |

Los IDs son UUID guardados como `String(36)`.

## Logging y observabilidad

- Middleware HTTP: genera o respeta `X-Request-ID`, lo devuelve en la respuesta, registra método, ruta,
  estado y duración (INFO / WARNING 4xx / ERROR 5xx).
- Contexto por contextvars: `request_id`, `client_ip` (X-Forwarded-For/X-Real-IP), `auth_status`,
  `user_id`, `username`, `user_role`, `user_agent`, `worker`, `job_id`, `video_id`.
- `SensitiveDataFilter` redacta `token=`, `password=`, `Bearer ...`, etc.
- `LOG_FORMAT=pretty|json`; nivel por `LOG_LEVEL` o DEBUG si `APP_ENV` es local/dev.
- El router `admin` expone `worker_events` (`/admin/worker/events`, `/admin/worker/logs`), cola RQ
  (`/admin/queue/jobs`) y auditoría (`/admin/audit`). Lo usaba el backoffice viejo; queda hasta el 1.10.
- Desde el 1.3c-3, la cola y los eventos son de `media`: puertos `ProcessingQueueAdmin` y `WorkerEventLog`
  (`media/domain/operations.py`), casos de uso en `media/application/queue_operations.py` y adaptadores
  `RqProcessingQueueAdmin` y `SqlAlchemyWorkerEventLog` (misma tabla `worker_events`). El worker guarda sus
  eventos con `media.public.record_worker_event`, que nunca falla. Las rutas `/admin/queue/*` usan esos casos de uso.


## Despliegue

| Fichero | Uso |
| --- | --- |
| `docker-compose.dev.yml` | Código montado, `--reload`, puerto de la API publicado en `0.0.0.0`. |
| `docker-compose.yml` | Producción simple: API (con el backoffice) en `127.0.0.1`, MySQL/Redis internos. |
| `docker-compose-reverse-proxy.yml` | Producción con Nginx (TLS, solo `API_DOMAIN`), Certbot y perfil `bootstrap`. |

Contenedores `polaris_*` (salvo `jaimito_worker`) en la red `polaris_network`; volúmenes `mysql_data` y `video_storage`.

Los compose leen `stack.env` (Portainer) y `.env` si existen.

## Flujos actuales

Diagramas del comportamiento de `develop` a 2026-11-24 (tras la fase 0). Si el código cambia, actualizar el diagrama correspondiente.

### 1. Servicios y conexiones

```mermaid
flowchart LR
    subgraph Clientes
        FE["Frontend público<br/>(otro repositorio)"]
        BO["Navegador<br/>backoffice Mateu"]
        DC["Discord<br/>(abre /clip)"]
    end

    NGX["nginx<br/>TLS, API_DOMAIN<br/>(solo compose reverse-proxy)"]

    subgraph Stack["Docker Compose"]
        API["api<br/>FastAPI + Uvicorn :8000<br/>migraciones al arrancar<br/>backoffice Mateu en /backoffice"]
        WK["worker jaimito_worker<br/>RQ Worker + FFmpeg"]
        DB[("mysql 8.4")]
        RD[("redis 7<br/>cola RQ")]
        VOL[["volumen video_storage"]]
    end

    subgraph Externos
        KC["Proveedor OIDC<br/>(Keycloak)"]
        ST["Steam Web API"]
        SG["SteamGridDB API"]
        DW["Discord webhook"]
    end

    FE -->|HTTPS + Bearer| NGX
    BO -->|HTTPS + cookie de sesión| NGX
    DC -->|GET /clip/id/h264| NGX
    NGX -->|/ y /backoffice| API

    API -->|SQLAlchemy / PyMySQL| DB
    API -->|enqueue / inspección de registros| RD
    API -->|lee y escribe ficheros| VOL
    API -->|code ↔ tokens, JWKS| KC
    API -->|GetOwnedGames, ResolveVanityURL| ST
    API -->|search, games, grids| SG

    WK -->|consume la cola| RD
    WK -->|estado de vídeo, worker_events| DB
    WK -->|ffprobe / ffmpeg| VOL
    WK -->|POST mensaje| DW
```

Sin el compose de reverse proxy, los clientes llegan directamente a `api` y `backoffice` en `127.0.0.1`
(producción) o en `0.0.0.0` (dev).

### 2. Dependencias entre módulos (imports reales)

Generado a partir de los imports de `app/` (sin `app.bootstrap`, que monta todos los módulos). Las etiquetas son
las capas del módulo de destino que se importan. Todo lo que cruza módulos está en las excepciones de `.importlinter` (B-086).

```mermaid
flowchart TB
    subgraph modules["app/modules"]
        ACCOUNTS[accounts]
        CATALOG[catalog]
        INTERACTIONS[interactions]
        MEDIA[media]
        VIDEOS[videos]
        STEAM[steam]
        ADMIN[admin]
    end
    WORKERS["app/workers"]
    SHARED["app/shared<br/>db, unidad de trabajo, Actor, logging, idempotencia"]
    ADMIN -->|domain, infrastructure, wiring| ACCOUNTS
    ADMIN -->|domain, infrastructure, wiring| MEDIA
    ADMIN -->|application, domain, infrastructure, wiring| VIDEOS
    CATALOG -->|wiring| STEAM
    INTERACTIONS -->|application, domain, entrypoints, infrastructure, wiring| VIDEOS
    MEDIA -->|application, domain, entrypoints, infrastructure, wiring| VIDEOS
    VIDEOS -->|infrastructure| ACCOUNTS
    VIDEOS -->|domain, entrypoints, infrastructure| CATALOG
    VIDEOS -->|application, domain, entrypoints, wiring| INTERACTIONS
    VIDEOS -->|application, domain, infrastructure, wiring| MEDIA
    WORKERS -->|infrastructure| ACCOUNTS
    WORKERS -->|infrastructure| ADMIN
    WORKERS -->|application, domain, infrastructure| MEDIA
    ACCOUNTS --> SHARED
    ADMIN --> SHARED
    CATALOG --> SHARED
    INTERACTIONS --> SHARED
    MEDIA --> SHARED
    STEAM --> SHARED
    VIDEOS --> SHARED
    WORKERS --> SHARED
```

A tener en cuenta para B-086:
- `shared` ya no depende de ningún módulo (paso 0.5) y el ciclo `auth ↔ users` desapareció con `accounts` (paso 0.3).
- Quedan ciclos `videos ↔ media` y `videos ↔ interactions`: `videos` les pide favoritos, reacciones, ficheros y estado
  de procesado, y ellos usan la entidad `Video`. Se rompen con los `public.py` y los eventos de la fase 1.
- `admin` y `app/workers` usan la `infrastructure` de otros módulos.

### 3. Ciclo de vida de una petición HTTP

```mermaid
sequenceDiagram
    autonumber
    participant C as Cliente
    participant MW as Middleware de logging
    participant DEP as Depends (wiring)
    participant R as Ruta
    participant UC as Caso de uso
    participant REPO as Repositorio SQLAlchemy
    participant DB as MySQL

    C->>MW: Petición (X-Request-ID opcional)
    MW->>MW: request_id, client_ip, user_agent, auth_status → contextvars
    MW->>DEP: call_next
    DEP->>DEP: get_db() abre Session (la comparten repositorios y UnitOfWork)
    DEP->>DEP: get_current_actor / optional: accounts decodifica el JWT, carga User y devuelve Actor
    DEP->>R: inyecta casos de uso, repositorios y UnitOfWork
    R->>R: normaliza y valida la entrada
    R->>UC: execute(command)
    UC->>REPO: puerto de dominio
    REPO->>DB: SQL
    DB-->>REPO: filas
    REPO-->>UC: entidades de dominio (mappers)
    UC->>DB: UnitOfWork.commit() si hubo escrituras
    UC-->>R: resultado o excepción de aplicación
    R-->>MW: Response, o HTTPException mapeada
    MW->>MW: log "Request completed" (INFO, WARNING si 4xx, ERROR si 5xx)
    MW-->>C: Response + X-Request-ID
```

### 4. Login local y refresh

```mermaid
sequenceDiagram
    autonumber
    participant C as Cliente
    participant API as /auth
    participant LU as LoginUser
    participant UR as UserRepository
    participant JWT as JwtService

    C->>API: POST /auth/login (JSON o form)
    API->>LU: execute(username, password)
    LU->>UR: get_by_username
    alt no existe, no es local, contraseña incorrecta
        LU-->>API: InvalidCredentialsError
        API-->>C: 401
    else inactivo
        LU-->>API: InactiveUserError
        API-->>C: 403
    else correcto
        LU->>UR: update(last_login_at)
        LU->>LU: UnitOfWork.commit()
        LU->>JWT: access (15 min) + refresh (7 días)
        API-->>C: 200 {access_token, refresh_token, user}
    end

    Note over C,API: Más tarde, el access token caduca
    C->>API: POST /auth/refresh {refresh_token}
    API->>JWT: decode_refresh_token (type=refresh)
    API->>UR: get_by_id; debe existir y estar activo
    API-->>C: 200 con un par nuevo (sin estado en servidor; el anterior sigue siendo válido)
```

### 5. Login OIDC

```mermaid
sequenceDiagram
    autonumber
    participant B as Navegador (frontend o backoffice)
    participant API as API /auth/oidc
    participant KC as Proveedor OIDC
    participant OL as OidcLogin
    participant UR as UserRepository

    B->>API: GET /auth/oidc/authorize?return_to=...
    API->>API: valida el dominio de return_to (allowed_frontend_domains o CORS)
    API->>API: state = JWT firmado (aud oidc-login, 10 min, frontend_origin, return_to)
    API-->>B: {authorization_url, state}
    B->>KC: redirección a authorization_url
    KC-->>B: login del usuario
    KC->>API: GET /auth/oidc/callback?code&state (redirect_uri)
    API->>API: valida state
    API->>OL: execute(code)
    OL->>KC: canje code → tokens y verificación con JWKS
    OL->>UR: get_by_oidc_subject
    alt no existe
        OL->>UR: create (username único, rol por defecto, o admin si está en admin_group)
    else existe
        OL->>UR: update claims (nombre, email, grupos)
    end
    OL->>OL: UnitOfWork.commit()
    OL->>UR: update(last_login_at)
    OL->>OL: UnitOfWork.commit()
    OL-->>API: access + refresh
    API-->>B: 303 a frontend_origin + frontend_callback_path?access_token&refresh_token&return_to
    Note over B: Alternativa: POST /auth/oidc/callback {code, state} → tokens en JSON
```

### 6. Subida de vídeo

```mermaid
sequenceDiagram
    autonumber
    participant C as Cliente
    participant R as POST /videos
    participant IR as IdempotencyRepository
    participant UV as UploadVideo
    participant VS as LocalVideoStorage
    participant FP as ffprobe
    participant VR as VideoRepository
    participant Q as RqVideoProcessingQueue
    participant RD as Redis

    C->>R: multipart (file, metadata) + Idempotency-Key opcional
    R->>R: normaliza los campos y calcula el hash (metadata + contenido)
    opt hay Idempotency-Key
        R->>IR: get o start(scope videos.upload, user, key)
        alt completada con el mismo hash
            R-->>C: respuesta guardada (replay)
        else hash distinto, o aún en curso
            R-->>C: 409
        end
    end
    R->>UV: execute(command)
    UV->>VS: save_original (valida MIME, escribe por chunks de 1 MiB, comprueba el tamaño)
    VS->>FP: duración
    alt vacío, demasiado grande, demasiado largo o MIME no permitido
        VS-->>R: VideoUploadError (se borra la carpeta)
        R-->>C: 400 / 413
    end
    UV->>VR: create(status=pending)
    UV->>UV: UnitOfWork.commit() (si falla: rollback y borra el original)
    R->>Q: enqueue(video_id)
    Q->>RD: fetch_job(video-processing-id); si no está activo, se encola
    alt Redis falla
        R->>VR: delete
        R->>R: UnitOfWork.commit()
        R->>VS: delete_video_files
        R-->>C: 503
    end
    R->>IR: complete(201, body)
    R-->>C: 201 VideoDetail (pending)
```

### 7. Arranque del worker y procesado de un trabajo

```mermaid
sequenceDiagram
    autonumber
    participant W as worker main()
    participant RD as Redis / RQ
    participant DB as MySQL
    participant J as process_video_job
    participant PV as ProcessVideo (media)
    participant TR as FfmpegVideoTranscoder
    participant FS as video_storage
    participant DW as Discord

    W->>DB: worker_event jaimito.worker.waking_up
    W->>RD: ping
    W->>DB: worker_event redis_ready
    W->>DB: list_by_processing_status(pending)
    W->>RD: re-encola los pendientes (reconciliación)
    W->>DB: worker_event video.pending_jobs.reconciled
    W->>RD: Worker.work() (bloquea)
    RD->>J: job video-processing-id
    J->>DB: worker_event video.job.received
    J->>PV: execute(video_id, raise_on_error)
    PV->>DB: mark_processing + commit
    PV->>TR: transcode
    TR->>FS: ffprobe del original
    TR->>FS: ffmpeg → processing_tmp (original_h264 si es AV1, low_h264 ≤720p, thumbnail en el segundo 1)
    TR->>FS: mueve a variants/ y thumbnails/
    alt éxito
        PV->>DB: mark_processed (ready, variantes, dimensiones) + commit
        J->>DW: notify_video_ready (si está activo, es público y ready)
        J->>DB: worker_event video.processing.completed (+ discord.webhook.sent o failed)
    else error
        PV->>DB: mark_failed + video_processing_errors + commit
        J->>DB: worker_event video.processing.failed
        J-->>RD: excepción → RQ reintenta (Configuración › Procesado)
    end
```

### 8. Estados de un vídeo

```mermaid
stateDiagram-v2
    [*] --> pending: POST /videos
    pending --> processing: el worker toma el job
    processing --> ready: transcode correcto
    processing --> failed: error (reintento de RQ ⇒ vuelve a processing)
    failed --> pending: retry de super_admin (borra las salidas)
    processing --> pending: retry de super_admin
    pending --> pending: retry de super_admin / reconciliación al arrancar
    ready --> [*]: DELETE
    failed --> [*]: DELETE
```

### 9. Reintento desde el backoffice

```mermaid
sequenceDiagram
    autonumber
    participant BO as Backoffice
    participant R as POST /admin/videos/id/processing/retry
    participant VR as MediaProcessingRepository
    participant VS as VideoStorage
    participant Q as Cola RQ
    participant EV as AdminEventRecorder

    BO->>R: (super_admin)
    R->>VR: get_by_id
    alt no existe o ya está ready
        R->>EV: audit (rejected)
        R-->>BO: 404 / 409
    end
    R->>VS: delete_processing_outputs
    R->>VR: reset_processing (pending)
    R->>R: UnitOfWork.commit()
    R->>Q: enqueue(force=True)
    R->>EV: audit (success) + worker_event de retry solicitado
    R-->>BO: 200 AdminVideoDetail
```

### 10. Acceso a ficheros de vídeo

```mermaid
flowchart TD
    A["GET /videos/id/stream · /download · /thumbnail · /clip/id<br/>(módulo media)"] --> B{"¿Hay token?"}
    B -- no --> C[usuario anónimo]
    B -- sí, válido --> D[usuario autenticado]
    B -- sí, inválido --> C
    C --> E{"can_view_video"}
    D --> E
    E -- "is_registered_only y anónimo" --> F[403]
    E -- permitido --> G{endpoint}
    G -- download --> H["original como attachment"]
    G -- "stream?variant_type=original" --> H2["original inline"]
    G -- "stream (otras variantes), clip" --> I{"¿ready?"}
    I -- no --> J[409]
    I -- sí --> K["variante: low_h264, o original_h264 en /clip"]
    G -- thumbnail --> L["thumbnail.jpg"]
    H & H2 & K & L --> M{"¿existe en disco?"}
    M -- no --> N[404]
    M -- sí --> O["FileResponse desde Uvicorn"]
```

### 11. Integraciones con Steam y SteamGridDB

```mermaid
sequenceDiagram
    autonumber
    participant C as Cliente
    participant SR as GET /steam/users/id/games
    participant SC as SteamClient
    participant ST as Steam Web API
    participant SSG as StoreSteamGame
    participant DB as MySQL
    participant CR as POST /category/steam/import
    participant SG as SteamGridDB

    C->>SR: steam_id, vanity o URL
    SR->>SC: get_owned_games
    SC->>ST: ResolveVanityURL (si hace falta)
    SC->>ST: GetOwnedGames
    SR->>SSG: upsert por appid de cada juego válido
    SSG->>DB: steam_games + commit
    SR-->>C: juegos con URLs de imagen del CDN de Steam

    C->>CR: admin {steam_appid o steamgriddb_game_id, URLs opcionales}
    CR->>SG: games/steam/appid o games/id
    CR->>SG: grids 600x900 y 920x430 (si no se dieron URLs)
    CR->>DB: upsert_steam_category (guarda solo URLs) + commit
    CR-->>C: 201 categoría
```

### 12. Autenticación del backoffice

```mermaid
sequenceDiagram
    autonumber
    participant UI as Página del backoffice
    participant HC as httpClient.apiRequest
    participant LS as localStorage
    participant API as API

    UI->>HC: apiRequest(path)
    HC->>LS: access_token
    HC->>API: petición con Bearer
    alt 401 y hay refresh_token (primer intento)
        HC->>API: POST /auth/refresh
        alt correcto
            HC->>LS: guarda tokens y user
            HC->>API: repite la petición original
        else falla
            HC->>LS: clearStoredToken
        end
    else 401 / 403 definitivo
        HC->>LS: clearStoredToken → RequireAuth redirige a /login
    end
    API-->>UI: datos (TanStack Query)
```

## Plan de fases hacia V2

Aprobado el 2026-11-24. Las fases del backoffice están en `docs/notes/backoffice.md` › Fases.

Reglas para cada paso:
- los tests siguen en verde;
- `lint-imports` pasa y su lista de excepciones solo se reduce;
- se revisa con la persona `reviewer`;
- los commits los hace el usuario.

### Fase 0: ordenar la casa

Se cambia la organización del código, pero no el comportamiento ni las URLs.

1. **0.1** ✅ (2026-11-24) Fijar las versiones de `requirements/*.txt` con las que funcionan hoy. Se comprueba instalando desde cero y pasando los tests.
2. **0.2** ✅ (2026-11-24) Activar import-linter (B-086), con los pasos aprobados en el backlog. No cambia código de la aplicación.
3. **0.3** ✅ (2026-11-24) Crear `accounts` uniendo `auth` y `users`, lo que elimina el ciclo. Las rutas `/auth/*` y `/users/*` no cambian.
4. **0.4** ✅ (2026-11-24) Sacar `catalog` (categorías y tags) e `interactions` (favoritos y reacciones) de `videos`.
   - Las tablas no cambian de nombre.
   - Los joins entre tablas de módulos distintos se apuntan como hallazgos y se corrigen poco a poco.
5. **0.5** ✅ (2026-11-24) Crear `media`, con el almacenamiento y FFmpeg (que salen de `shared`), las rutas de ficheros y el procesado. `shared` deja de depender de `videos`.
6. **0.6** ✅ (2026-11-24) `Actor` y `get_current_actor` en `shared`, implementados por `accounts` detrás de un puerto. Las respuestas 401 y 403 no cambian.
7. **0.7** ✅ (2026-11-24) Unidad de trabajo: los repositorios dejan de hacer `commit`.
   - Se hace módulo a módulo.
   - Incluye tests de que un fallo a mitad no deja nada guardado.
8. **0.8** ✅ (2026-11-24) Actualizar la documentación: `architecture.md`, `api.md`, `AGENTS.md` y `session-notes.md`.

Fuera de la fase 0: `admin` y el backoffice actual, los módulos nuevos vacíos, las funciones nuevas y Mateu.

### Fase 1: cimientos de V2

Por orden de dependencia:

1. **1.1** ✅ (2026-11-25) El comando `app`, con `generate-key`, `create-superuser` y `reset-password` (B-065).
2. **1.2** ✅ (2026-11-25) Base del backoffice nuevo con Mateu (B-090). Ver `backoffice.md` › Fases.
3. **1.3** Configuración persistida (B-064): módulo `settings` y secretos cifrados. Se quitan las variables del `.env`. Es la primera pantalla del backoffice nuevo.
   - **1.3a** ✅ (2026-11-25) Módulo `settings`, pantallas generadas y piloto `InteractionsSettings.max_reactions_per_user`. Ver «Configuración persistida».
   - **1.3b** ✅ (2026-11-25) El resto de variables, módulo a módulo; mínimos y máximos opcionales en las subidas; CORS dinámico.
   - **1.3c** Pantallas de operación en Mateu (B-117): el backoffice viejo se borró el 2026-11-25 (decisión del usuario) y hasta
     tenerlas esas tareas solo se hacen por la API. Por partes:
     - **1.3c-1** ✅ (2026-11-25) Usuarios: casos de uso de gestión de cuentas (sacados de las rutas `/users`), puerto `AuditLog`
       y pantalla «Usuarios».
     - **1.3c-2** ✅ (2026-11-25) Vídeos: pantalla `videos` (listado paginado en la base, búsqueda, filtros de estado y visibilidad, detalle con variantes); «Reprocesar» y «Borrar» sobre filas marcadas, solo super admin. Casos de uso `RetryVideoProcessing` (`media`) y `DeleteVideo` auditan `video.processing.retry` y `video.delete` (este solo si borra un super admin un clip ajeno). `Actor` lleva `name`.
     - **1.3c-3** ✅ (2026-11-26) Cola y worker: cola RQ y `worker_events` pasan de `admin` a `media` (puertos, casos de uso
       auditados, adaptadores); pantallas «Cola» (reencolar, borrar, vaciar fallidos; solo super admin) y «Eventos del worker»
       (paginada, búsqueda, filtros, detalle con metadatos). Sin vista de consola aparte. Arreglado B-124 (reencolar perdía el job).
     - **1.3c-4** ✅ (2026-11-26) Auditoría y panel: lectura de la auditoría (`AuditTrail`) y pantalla «Auditoría» de solo
       lectura; la portada «Estado» pasa a `app/bootstrap/backoffice/status.py` y junta usuarios, clips por estado, cola
       (`QueueSummary`, con workers conectados) y los últimos clips fallidos. B-117 cerrado.
4. **1.4** ✅ (2026-11-26) Puerto `DistributedLock`, de momento solo con el adaptador de MySQL (B-096). Ver «Candado distribuido».
5. **1.5** NATS, bus, outbox y relay, `processed_messages` y correlación (B-087).
   - **1.5a** ✅ (2026-11-26) Eventos y outbox, sin NATS. Ver «Eventos y outbox».
   - **1.5b** ✅ (2026-11-26) NATS JetStream y puerto `EventBus` (adaptador y doble). Ver «Bus de eventos».
   - **1.5c** ✅ (2026-11-26) Relay con `DistributedLock`, aviso tras el commit, revisión cada 5 s y purga; orden `app worker relay` hasta el 1.7. Ver «Relay del outbox».
   - **1.5d** ✅ (2026-11-26) Hallazgos propios antes del 1.6: B-126 (usuario en los logs), B-125 (fechas con fracciones), B-112 y B-116.
6. **1.6** Orquestador y scheduler (B-093 y B-066): flujos, pasos, reintentos y muertos.
   - **1.6a** ✅ (2026-11-26) Orquestador: módulo `orchestration`, tablas `flows` y `flow_steps`, reintentos, muertos y vigilancia de pasos sin respuesta; `app worker orchestrator`. Ver «Orquestador».
   - **1.6b** ✅ (2026-11-26) Ejecutor de trabajos (`app worker jobs`) y flujo piloto: borrado de ficheros de un clip (`videos.clip.deleted` → `jobs.media.files.delete`).
   - **1.6c** ✅ (2026-11-26) Scheduler: tabla `schedules`, cron editable, «lanzar al iniciar» o «saltar»; primera tarea, la purga de flujos.
   - **1.6d** ✅ (2026-11-27) Pantallas: flujos, muertos («Reintentar», «Descartar»), tareas programadas («Lanzar ahora») y cifras en «Estado».
7. **1.7** Supervisor (B-088).
   - **1.7a** ✅ (2026-11-27) Cuadrilla de procesos y apagado ordenado: `app worker`, con el relay y el orquestador en hilos y los trabajos en procesos hijo; ajustes «Supervisor». Ver «Supervisor».
   - **1.7b** ✅ (2026-11-27) Escalado: regla de escalado, estado del consumidor y `max_ack_pending`, memoria y núcleos, eventos `worker.*`. Ver «Supervisor» › «Escalado».
   - **1.7c** Visibilidad, compose y B-129: tabla `worker_nodes`, «Workers» en «Estado», servicio `supervisor` en el compose de desarrollo y NATS de pruebas.
8. **1.8** Procesado de vídeo en el orquestador y retirada de RQ (B-089).
9. **1.9** Sesiones y tokens (B-067 y B-003): tabla de sesiones, rotación, cookie y código OIDC de un solo uso.
10. **1.10** Retirar el router `admin`, cuando las pantallas de Mateu cubran lo que hacía (el backoffice viejo ya no existe).

### Fase 2: funcionalidades de V2

Primero, la ACL (B-068), porque casi todo depende de ella. Después:
- enlaces temporales;
- vistos, comentarios y miniatura;
- clipeadores, carrusel y Discord;
- backups, importación y exportación;
- fusión de cuentas;
- el resto de motores (B-096).

El orden fino se decide al llegar. MultiPOV y el modo demo quedan para V2.1.

## Cosas a decidir

Decisiones abiertas para el cambio de arquitectura y para V2. Al cerrar una, se anota aquí la decisión
(o se quita de la lista) y se actualiza el backlog.

### Ya decididas (referencia)

- Monolito modular orientado a eventos, preparado para extraer servicios en el futuro.
- Broker: NATS JetStream. RQ se retira.
- Redis se mantiene como almacenamiento volátil, para que lo efímero no acabe en MySQL.
- Escalado del worker: procesos dentro de su contenedor, gestionados por un supervisor.
- Cada owner despliega su instancia: plug and play, sin intervención de devops.
- **(1) Límites entre módulos:**
  - Cada módulo expone una API pública en `app/modules/<modulo>/public.py`. Desde fuera solo se importa eso; `domain`, `application`, `infrastructure` y las tablas son privados.
  - El paso siguiente natural será comunicar más por eventos y, si llega a hacer falta, un API manager o gateway. Por ahora no.
  - Identidad de la petición: un `Actor` común (id, rol) en `shared`. Las rutas lo obtienen con una única dependencia (`get_current_actor` y variantes por rol). `auth` la implementa detrás de un puerto.
    Hoy el `Actor` sale de validar el JWT en local. Con un gateway futuro, se cambia el adaptador para que lo lea de la identidad que reenvíe el gateway, sin tocar las rutas.
  - `users` es dueño de los datos del usuario; `auth`, de las credenciales y los tokens, y usa `users.public`. Así se rompe el ciclo `auth ↔ users`.
  - `shared` solo contiene lo genérico: db, logging, eventos, configuración y `Actor`. El almacenamiento y el transcodificador de vídeo pasan al módulo `media`; Discord, más adelante, a un módulo de notificaciones.
- **(2) Propiedad de las tablas, estricta:**
  - Cada módulo es el único que lee y escribe sus tablas. No hay joins ni consultas SQL entre tablas de módulos distintos.
  - Si un módulo necesita datos de otro, se los pide a su `public.py` o mantiene una copia propia actualizada con eventos (p. ej. `user.updated`).
- **(4) Mapa de módulos de V2:**

  | Módulo | Contenido | Origen | V2 |
  | --- | --- | --- | --- |
  | `accounts` | Usuarios, perfil, avatar, roles, credenciales, login local y OIDC, tokens, sesiones, fusión de cuentas | `auth` + `users` | RNF-01, RNF-10, RNF-12 (primer superusuario) |
  | `access` | ACL y enlaces temporales | nuevo | RF-03, RF-12 |
  | `videos` | El clip como entidad: título, descripción, propietario, estado | `videos` | RF-10 |
  | `media` | Ficheros, variantes, miniaturas, procesado con FFmpeg, separación de audio | `videos` + `shared/providers/storage` | RNF-11, parte de RF-04 |
  | `catalog` | Categorías, tags, sugerencias de tags, importación de SteamGridDB | `videos` | RF-11, RNF-03, RNF-06 |
  | `interactions` | Favoritos, reacciones, vistos, comentarios | `videos` | RF-02, RF-06 |
  | `clippers` | Perfil de clipeador: proyección construida con eventos de `videos` y `catalog` | nuevo | RF-05 |
  | `discovery` | Carrusel diario y, más adelante, popularidad | nuevo | RNF-07 |
  | `multipov` | Composiciones MultiPOV | nuevo | RF-04 |
  | `notifications` | Webhooks de Discord, SMTP, embeds | `shared/providers` | RNF-09 |
  | `backups` | Copias de seguridad, importación y exportación | nuevo | RF-08, RF-09 |
  | `settings` | Configuración editable y modo demo | nuevo | RNF-12, RNF-04 |
  | `steam` | Integración con Steam Web API | `steam` | — |

  - Plataforma (en `shared`, no son módulos de negocio): bus de eventos y outbox, cola de trabajos y supervisor, base de datos, logging y `Actor`.
  - `admin` desaparece con el backoffice metadata-driven.
  - Dirección de dependencias: `accounts` es la base y no depende de ningún módulo de negocio. `clippers` y `discovery` son proyecciones que dependen de otros y de las que nadie depende.
- **(5) Síncrono y asíncrono:**
  - La API sigue síncrona (rutas `def`, SQLAlchemy síncrono, PyMySQL). No habla con NATS: solo escribe en el outbox dentro de su transacción.
  - Las piezas de mensajería son asíncronas (`nats-py`): relay del outbox, supervisor y bucle de los consumidores. El trabajo pesado o síncrono se ejecuta en procesos hijo (FFmpeg) o en hilos (repositorios síncronos).
  - Pasar la API a async queda para más adelante (B-091), cuando haya un motivo medible.
- **(6) Versionado de la API: corte único, sin prefijo.**
  - Las rutas actuales se cambian directamente para V2.
  - Frontend y backend se despliegan siempre juntos: la pipeline de devops genera un único compose, y el público solo despliega esa imagen conjunta. No se mantiene una versión antigua de la API.
  - Consecuencia: durante el desarrollo de V2, `develop` deja de ser compatible con el frontend actual. Los cambios de contrato se coordinan con el equipo de frontend y se reflejan en `docs/notes/api.md` y en OpenAPI.
- **(7) Procesos y despliegue:**
  - Una sola imagen con dos roles de aplicación, que se eligen con el comando de arranque:
    - `api`: solo FastAPI.
    - `worker`: el supervisor, que dentro arranca el relay del outbox, el scheduler, los consumidores de eventos y los procesos de procesamiento.
  - Servicios de infraestructura: `nats`, `redis`, `mysql`.
  - Controles contra la saturación en el supervisor:
    - el tope de procesos concurrentes se calcula a partir de los núcleos disponibles (p. ej. núcleos − 1) y es ajustable en la configuración;
    - el consumidor de JetStream solo pide los trabajos que caben (`max_ack_pending`), y el resto espera persistido en la cola;
    - los procesos de procesamiento arrancan con prioridad baja (`nice`);
    - los hilos de FFmpeg están limitados por proceso.
  - Límites de CPU y memoria del contenedor `worker`: el backend documenta los valores recomendados y devops los aplica.
  - Para escalar más allá de una máquina, se lanzan más contenedores `worker` en otras máquinas contra el mismo NATS, sin cambiar código.
  - El compose final lo monta devops en su pipeline. El backend mantiene `docker-compose.dev.yml` para desarrollar.
- **Configuración orientada al backoffice:** todo parámetro funcional u operativo nuevo (límites, retenciones, topes, integraciones) se diseña para guardarse en la configuración persistida (B-064) y editarse desde el backoffice, no fijado en el `.env`. En el `.env` solo queda lo necesario para arrancar y conectar: `DATABASE_URL`, `NATS_URL`, `REDIS_URL`, `SECRET_KEY`, `ENCRYPTION_KEY`. Hasta que exista B-064, los parámetros nuevos llevan un valor por defecto en código.
- **Orquestación central (cerebro):**
  - Un orquestador coordina todos los flujos entre módulos. Los módulos no reaccionan directamente a los eventos de otros módulos.
    - Cada módulo emite sus eventos (hechos) y ejecuta las órdenes que recibe.
    - El orquestador escucha los eventos, decide el siguiente paso y envía órdenes o trabajos.
  - Los flujos se definen en código, uno por proceso: subida y procesado, borrado, backups, etc.
  - El estado de cada flujo en curso (paso actual, reintentos, error) se guarda en MySQL y se puede consultar y relanzar desde el backoffice.
  - Corre dentro del rol `worker`. Solo hay una instancia activa cada vez, elegida por candado; si su worker muere, otro toma el relevo.
  - Solo puede importar el `public.py` de cada módulo (eventos y órdenes), igual que el resto.
  - El backoffice ofrece una vista de control: outbox, streams, trabajos muertos y flujos en curso.
  - Los eventos pendientes de publicar siguen en el outbox de MySQL, no en el orquestador ni en Redis, para mantener la atomicidad con los datos.
- **Motores de base de datos soportados:** MySQL, MariaDB y PostgreSQL.
  - Lo específico de cada motor va detrás de puertos con un adaptador por motor: `DatabaseBackupTool` (decisión 38b) y `DistributedLock` (decisión 11b).
  - Las migraciones de Alembic se escriben portables, sin construcciones propias de un solo motor.
  - Se cuidan las diferencias de colación y mayúsculas, el soporte de emoji (`utf8mb4` en MySQL y MariaDB) y los tipos JSON.
  - Los tests de integración se ejecutan contra los tres motores. El backend deja los comandos y devops lo integra en Jenkins.
  - Para mudarse de motor se usa la exportación e importación en formato neutro de RF-09 (decisión 39), no los volcados nativos.
  - Tarea: B-096.
- **Backoffice:** el router `admin` actual desaparecerá. El backoffice pasará a una SPA genérica *metadata-driven*, al estilo de Mateu: el backend describe vistas, formularios y acciones como metadatos, y la SPA los pinta. El diseño (pantallas, vistas y contrato de metadatos) se hace aparte, en `docs/notes/backoffice.md`.

### Arquitectura general

1. ~~Límites entre módulos.~~ Decidido (ver arriba). Queda por concretar el contenido de cada `public.py` al implementar B-086, y la caché en Redis de «usuario activo» quedó decidida en el punto 24.
2. ~~Propiedad de las tablas.~~ Decidido: estricta (ver arriba).
3. ~~Control de límites.~~ Decidido: import-linter, activado desde el principio. Lo que hoy se incumple va a una lista de excepciones, cada una ligada al backlog. Se arregla según vaya saliendo y la lista solo puede encogerse. Es la **primera prioridad** del trabajo.
4. ~~Módulos nuevos de V2.~~ Decidido: mapa de módulos (ver arriba).
5. ~~Sync o async.~~ Decidido: API síncrona y mensajería asíncrona; la API async, más adelante (ver arriba).
6. ~~Versionado de la API.~~ Decidido: corte único sin prefijo; frontend y backend se despliegan siempre juntos (ver arriba).
7. ~~Estructura de despliegue.~~ Decidido: imagen única con roles `api` y `worker` y controles de saturación (ver arriba). Los compose de producción se mantienen como referencia y se borran al final (B-092).

### Eventos y mensajería

8. ~~Catálogo de eventos.~~ Decidido: nombres `<módulo>.<entidad>.<verbo en pasado>`, subject `cliponomicon.events.<nombre>`, versión dentro del mensaje, clases Pydantic exportadas en `public.py`, catálogo en `docs/notes/events.md` con la primera iteración.
9. ~~Formato común.~~ Decidido: CloudEvents 1.0 con extensiones `dataversion`, `correlationid`, `causationid` y `actorid`. Cada evento lleva los datos que necesitan sus consumidores, no solo ids. Versionado: preferir cambios compatibles (añadir campos opcionales); si algo rompe, se sube `dataversion` y conviven como mucho la versión actual y la anterior, con un conversor que se borra cuando caducan los eventos antiguos. Detalle en `docs/notes/events.md`.
10. ~~Streams y subjects de JetStream.~~ Decidido:
    - `EVENTS` (`cliponomicon.events.>`): retención por tiempo, 7 días; cada consumidor lee todos los eventos.
    - `JOBS` (`cliponomicon.jobs.>`): cola de trabajo; el mensaje se borra al confirmarse.
    - ~~`DEAD` (`cliponomicon.dead.>`): trabajos agotados, 30 días.~~ Retirado en la decisión 19: los muertos viven en las tablas del orquestador.
    - Para los streams: almacenamiento en disco, 1 réplica, deduplicación de 2 minutos por id y tope de tamaño.
    - Retenciones y topes configurables desde el backoffice; el worker los aplica a los streams cuando cambian.
11. ~~Outbox.~~ Decidido:
    - (11a) Una sola tabla `outbox` común en `shared`, con una columna que indica el módulo que escribió cada fila. Los módulos escriben a través del puerto del bus, nunca directamente.
    - (11b) Relay en el rol `worker`:
      - tras el commit, la API manda un aviso ligero por NATS y el relay publica al momento;
      - además, el relay revisa la tabla cada 5 s, configurable, por si se pierde algún aviso;
      - solo hay un relay activo cada vez, elegido con un candado de base de datos detrás del puerto `DistributedLock` (`GET_LOCK` en MySQL y MariaDB, `pg_advisory_lock` en PostgreSQL), que se libera solo si su worker muere, para mantener el orden;
      - publica en orden de creación.
    - (11c) Las filas publicadas se borran pasados N días, configurable desde el backoffice; 0 = no se borran nunca. Las no publicadas no se borran solas.
12. ~~Origen de los eventos.~~ Decidido:
    - Las entidades de dominio registran sus eventos en una lista interna ("cosas que me han pasado") cuando cambia su estado.
    - Una unidad de trabajo agrupa todo lo que hace un caso de uso en una sola transacción. Al confirmar, recoge los eventos de las entidades tocadas y los escribe en el `outbox` en esa misma transacción.
    - Los repositorios dejan de hacer `commit` por su cuenta; solo confirma la unidad de trabajo. Hoy hacen `commit` en casi cada método (`videos`, `users`, `steam`, idempotencia).
    - Se descarta que el repositorio emita eventos al guardar, porque no conoce la intención del cambio.
13. ~~Idempotencia de consumidores.~~ Decidido:
    - Siempre hay una tabla común `processed_messages` (consumidor, id del mensaje, fecha) en `shared`.
    - El consumidor apunta el id del mensaje dentro de la misma unidad de trabajo que su efecto. Si el id ya está, ignora el mensaje.
    - Además, cuando sea fácil, las acciones se diseñan para que repetirlas no cambie nada (p. ej. marcar como listo).
    - La purga de la tabla se configura desde el backoffice, como el outbox: N días, 0 = nunca.
14. ~~Correlación y trazas.~~ Decidido:
    - Cada acción que empieza (petición HTTP o tarea programada) recibe un número de seguimiento (`correlationid`). Si viene de HTTP, es su `request_id`.
    - El código común (unidad de trabajo, relay y bus) copia ese número automáticamente a cada evento, orden y trabajo derivado. `causationid` apunta al mensaje anterior.
    - El worker, el relay y el orquestador lo meten en los contextvars de logging, igual que hoy la API, así que cada línea de log lo lleva.
    - El orquestador guarda el número en el estado de cada flujo, y el backoffice lo muestra para buscarlo en los logs.
    - OpenTelemetry queda para más adelante (B-094).
15. ~~Logs, `worker_events` y auditoría.~~ Decidido:
    - Se deja de escribir a mano en `worker_events`. La actividad del backoffice sale del estado de los flujos del orquestador y de los eventos.
    - Lo que no es un flujo (arranque o parada del worker, cambios de escala del supervisor) se emite como eventos `worker.*`.
    - La tabla `worker_events` se borra cuando la nueva vista funcione, no antes.
    - La auditoría ("quién hizo qué") se decide en el bloque de seguridad; el `actorid` de cada evento ya da la base.

### Trabajos, worker y supervisor

16. ~~Modelo de trabajo.~~ Decidido:
    - Un trabajo es un paso de un flujo del orquestador. Un trabajo suelto (p. ej. un backup programado) es un flujo de un solo paso.
    - La fuente de verdad del estado (esperando, en marcha, terminado, fallido, reintentos, error) son las tablas de flujos y pasos del orquestador en MySQL. No hay una tabla `jobs` aparte.
    - JetStream (`JOBS`) solo reparte los trabajos entre workers. El backoffice consulta MySQL.
17. ~~Enum `JobType` y su versionado.~~ Decidido:
    - No hay un enum central en `shared`. Cada módulo declara sus tipos de trabajo (órdenes) en su `public.py`.
    - Cada tipo tiene una clase Pydantic con sus datos; las órdenes con datos inválidos se rechazan antes de ejecutarse.
    - Las órdenes usan el mismo formato CloudEvents que los eventos, con subject `cliponomicon.jobs.<módulo>.<acción>` (p. ej. `jobs.media.process`).
    - Mismas reglas de versionado que los eventos.
    - Catálogo en `docs/notes/events.md`, sección «Órdenes y trabajos».
    - Diferencia: un evento dice qué ha pasado y lo puede consumir cualquiera; una orden dice qué hacer y tiene un único destinatario.
18. ~~Reintentos.~~ Decidido:
    - Worker caído o colgado: JetStream redistribuye el trabajo cuando vence `ack_wait`. En los trabajos largos, el worker llama a `in_progress()` cada 30 s ("sigo con ello") para que no se lo quiten.
    - El worker responde con un error:
      - si es temporal, el orquestador reintenta con esperas crecientes;
      - si es permanente, no reintenta y marca el paso como fallido al momento.
      - Cada módulo clasifica sus errores (p. ej. en `media`, fichero corrupto = permanente).
    - El orquestador lleva la cuenta de intentos en la tabla de pasos y decide el siguiente intento. Al agotarlos, el paso pasa a muerto (punto 19).
    - Valores por defecto, editables en el backoffice: 3 intentos, esperas de 1, 5 y 15 min, y aviso «sigo con ello» cada 30 s.
19. ~~Cola de mensajes muertos.~~ Decidido:
    - No hay stream `DEAD`: se retira de la decisión 10.
    - Un trabajo muerto es un paso marcado como «muerto» en las tablas del orquestador, con su error y sus intentos.
    - En el backoffice: lista de muertos con «Reintentar» (el orquestador relanza desde ese paso) y «Descartar» (se cierra).
    - Purga a los N días (30 por defecto; 0 = nunca).
20. ~~Supervisor.~~ Decidido (valores por defecto, editables en el backoffice):
    - Escalado:
      - añade un proceso si hay trabajos pendientes en el consumidor de `JOBS` y no ha llegado al máximo;
      - quita uno tras 2 min sin trabajo;
      - no añade si la memoria supera el 85 %;
      - espera 15 s entre cambios (histéresis).
    - Mínimo 1 proceso; máximo núcleos − 1.
    - Cada hijo es un proceso separado (`multiprocessing`, arranque `spawn`) que ejecuta un trabajo cada vez y lanza FFmpeg con `subprocess`.
    - Si un hijo muere, el supervisor lo sustituye. Su trabajo vuelve por `ack_wait` (decisión 18).
    - Apagado ordenado:
      1. deja de pedir trabajos;
      2. espera a los que están en curso, hasta 5 min;
      3. devuelve a la cola (`nak`) los que no terminen.
21. ~~Scheduler.~~ Decidido:
    - El scheduler vive dentro del orquestador. Al vencer una programación, el orquestador arranca un flujo normal (p. ej. backup), con estado, reintentos y muertos visibles en el backoffice.
    - Como solo hay un orquestador activo (candado), no hay ejecuciones dobles aunque haya varios workers.
    - Las programaciones se guardan en formato cron. En el backoffice se editan con opciones sencillas ("cada día a las…", "cada N horas"), sin escribir cron a mano.
    - Cada tarea programada tiene en el backoffice la opción de qué hacer si se perdió su hora (worker apagado):
      - «lanzar al iniciar» (por defecto): se ejecuta una sola vez al arrancar, aunque se perdieran varias;
      - «saltar»: espera a la próxima hora.
22. ~~Transición desde RQ.~~ Decidido: corte directo sin compatibilidad con V1.
    - La versión nueva no recupera trabajos de RQ ni flujos de V1, y no tiene código de transición.
    - Antes de actualizar, el owner debe dejar terminar todos los procesos y apagar el servidor. El usuario lo avisará en el changelog.
    - Se elimina la reconciliación de clips `pending` al arrancar del worker actual.
23. ~~Backoffice de cola.~~ Decidido: datos y acciones que expone el backend para operar. La presentación se decide en `docs/notes/backoffice.md`.
    - Flujos en curso: paso actual, intentos y número de seguimiento, con el detalle de todos sus pasos.
    - Muertos: error e intentos, con las acciones «Reintentar» y «Descartar» (decisión 19).
    - Estado de colas: trabajos pendientes en `JOBS`, filas pendientes en el outbox y procesos activos por worker.
    - Tareas programadas: próxima ejecución, última ejecución y su resultado, con la acción «Lanzar ahora».
    - Acción «Cancelar» de un flujo en curso.
    - No se ofrece vaciar la cola entera de golpe.

### Redis (almacenamiento volátil)

24. ~~Qué va a Redis.~~ Decidido:
    - Contenido:
      - caché del carrusel;
      - progreso del procesado;
      - contadores de rate limiting;
      - cachés de comprobaciones frecuentes, como «usuario activo» (pendiente del punto 1) y, más adelante, decisiones de ACL.
    - Nunca va a Redis nada que no se pueda reconstruir: datos, outbox y estado de flujos van en MySQL.
    - Claves: `cliponomicon:<módulo>:<qué>:<id>`. Cada módulo solo toca sus claves.
    - Toda clave lleva TTL obligatorio.
25. ~~Sesiones y refresh tokens.~~ Decidido:
    - Hoy el refresh token es un JWT sin estado (`accounts/infrastructure/jwt_service.py`) que no se puede revocar.
    - Sesiones en MySQL, en una tabla de `accounts`: usuario, dispositivo/user agent, creación, último uso, caducidad y revocación.
    - El refresh token lleva el id de su sesión; al renovar se comprueba en la tabla que la sesión sigue abierta.
    - Rotación:
      - cada renovación entrega un refresh token nuevo e invalida el anterior;
      - si se reutiliza uno viejo, se revoca la sesión entera (detección de robo).
    - El access token sigue sin estado y dura poco (15 min por defecto). La expulsión inmediata la cubre la comprobación de «usuario activo» cacheada en Redis.
    - Permite listar y cerrar sesiones por usuario y trasladarlas en la fusión de cuentas (RNF-01).
26. ~~Qué pasa si Redis se pierde.~~ Decidido: la aplicación sigue funcionando con planes B (degradación controlada).
    - Carrusel: se calcula en el momento.
    - «Usuario activo» y otras cachés: se consulta MySQL.
    - Progreso del procesado: no se muestra; el procesado continúa.
    - Rate limiting: deja de aplicarse mientras Redis no está (fail-open).
    - Cada uso de un plan B se registra en los logs, y el estado de Redis forma parte de los datos de operación del backoffice.

### Seguridad y acceso (V2)

27. ~~Modelo de ACL.~~ Decidido (27a, 27b y 27c):
    - (27a) Decidido:
      - Una regla es: sujeto + permitir/bloquear + acción + alcance (instancia, categoría, tag o clip).
      - Sujetos: usuario concreto, anónimos (sin sesión) y registrados (con sesión).
      - El sujeto se guarda como tipo + id, para poder añadir más tipos sin cambiar las tablas (p. ej. grupos, B-095).
      - Acciones: ver (aparecer en listados, abrir y reproducir), descargar, interactuar (comentar, reaccionar, favorito) e insertar (embeber en Discord y otros sitios; añadida en la decisión 43).
      - El propietario del clip y los admins siempre pueden todo sobre él.
      - `is_registered_only` pasa a ser la regla «anónimos no pueden ver este clip».
    - (27b) Decidido: evaluación en listados.
      - `videos` pide a `access` (por su `public.py`) los filtros del actor: categorías bloqueadas, tags bloqueados, clips bloqueados y clips permitidos expresamente (estos ganan a los bloqueos de categoría o tag).
      - `videos` aplica esos filtros en su propia consulta SQL, con lo que la paginación queda correcta.
      - La respuesta se cachea en Redis; el plan B es volver a preguntar a `access`.
      - Para un clip concreto (detalle, ficheros, interacciones), `access` responde sí/no a «¿puede este actor hacer esta acción sobre este clip?».
      - La lógica de precedencia vive solo en `access` y se cubre con tests de todas las combinaciones.
    - (27c) Decidido: caché de decisiones.
      - Al cambiar cualquier regla, `access` borra todas las respuestas cacheadas.
      - Además, cada respuesta caduca a los 5 min (TTL de seguridad).
28. ~~Enlaces temporales.~~ Decidido:
    - (28a) Código aleatorio corto, URL-safe, de unos 22 caracteres (~128 bits), generado con `secrets`. Se descartan los secuenciales (adivinables) y los UUID (largos).
    - (28b) Funcionamiento:
      - `access` valida el código: que exista, no haya caducado y no esté revocado.
      - El enlace concede solo ese clip, con la ACL del enlace, que prevalece sobre la del clip.
      - Las peticiones de ficheros (`/stream`, `/download`, `/thumbnail`) llevan también el código y se validan de nuevo; la entrega sigue con `X-Accel-Redirect`.
      - Un enlace inválido, caducado o revocado devuelve un error genérico, sin revelar si el clip existe.
29. ~~Transporte de tokens OIDC (B-003).~~ Decidido: código de un solo uso.
    - El callback redirige al frontend solo con un código aleatorio (`?code=…`), válido una vez y durante 1 min.
    - El frontend lo canjea por POST y recibe los tokens en el cuerpo de la respuesta, nunca en la URL.
    - El código se guarda (hasheado) en la tabla de sesiones de la decisión 25. La sesión nace en estado «esperando canje» y pasa a activa al canjearse; no depende de Redis.
30. ~~«Recuérdame».~~ Decidido (30a y 30b):
    - (30a) Duraciones, todas editables en el backoffice (por defecto):
      - access token: 15 min, con y sin la casilla;
      - sin «Recuérdame»: la sesión dura hasta cerrar el navegador, con un máximo de 12 h;
      - con «Recuérdame»: 30 días desde el último uso; cada rotación renueva la caducidad;
      - tope absoluto de 90 días desde el login en cualquier caso.
    - (30b) Almacenamiento en el cliente. Opción de configuración «modo de entrega del refresh token», para cubrir cualquier despliegue de los owners:
      - `cookie` (por defecto):
        - refresh token en cookie `httpOnly`, `Secure`, `SameSite=Strict`, con `Path` limitado a `/auth/refresh`;
        - sin «Recuérdame», cookie de sesión (sin fecha); con «Recuérdame», persistente;
        - el access token va en el cuerpo de la respuesta y el cliente lo guarda solo en memoria;
        - vale para frontend y API en el mismo dominio o en subdominios del mismo dominio, con el dominio de la cookie y CORS configurables.
      - `body`: el refresh token va en el cuerpo de la respuesta (como hoy). Solo para frontend y API en dominios distintos. Se documenta como menos segura.
      - El backoffice actual (`localStorage`) se adapta en su diseño aparte (`docs/notes/backoffice.md`).
31. ~~Primer superusuario.~~ Decidido:
    - Comando `app create-superuser`:
      - pide usuario y contraseña (dos veces, sin eco) y no guarda nada en ficheros;
      - modo no interactivo con `--username` y `--password-stdin`, para scripts.
    - Si no existe ningún superusuario, la aplicación arranca igualmente y avisa en los logs en cada arranque y en el estado de la instancia. No falla, para evitar el bucle de reinicios en Docker.
    - Se eliminan `SUPER_ADMIN_USERNAME`/`SUPER_ADMIN_PASSWORD` y la siembra automática (`app/bootstrap/seed_super_admin.py`).
    - Comando `app reset-password <usuario>` para recuperar el acceso:
      - pide la contraseña nueva dos veces, sin eco;
      - revoca todas las sesiones del usuario (decisión 25);
      - lo registra en los logs.
      - Requiere acceso a la máquina y a Docker, así que no da poderes nuevos a quien ya controla la instalación.

### Configuración (V2 RNF-12)

32. ~~Esquema de la configuración persistida.~~ Decidido (32a, 32b, 32c y 32d):
    - (32a) Decidido:
      - Cada módulo declara su sección de configuración en su `public.py`, como una clase Pydantic con tipos, valores por defecto y límites. Los valores inválidos se rechazan con un mensaje claro.
      - El backoffice puede usar la definición de cada sección como metadatos para pintar el formulario.
      - Los valores por defecto viven en el código; en MySQL (tabla del módulo `settings`) solo se guarda lo que el owner cambia, con quién y cuándo.
      - Se guarda el historial de cambios para ver valores anteriores y volver atrás.
    - (32b) Decidido: secretos (SMTP, webhook de Discord, claves de SteamGridDB y OIDC…).
      - Se cifran en MySQL con una llave aparte, `ENCRYPTION_KEY` (variable de entorno nueva), distinta de `SECRET_KEY` para poder rotar cada una sin romper la otra.
      - Comando `app generate-key` para crear la llave.
      - En el backoffice son de solo escritura: se ven como `••••••` y solo se pueden reemplazar, nunca leer.
      - Nunca salen en logs ni en exportaciones (RF-09). En backups (RF-08) van cifrados.
      - Se documenta para el owner: perder la `ENCRYPTION_KEY` obliga a reescribir los secretos; hay que guardarla junto a los backups.
    - (32c) Precedencia, decidido: sin redundancia.
      - Lo que se configura en el backoffice no existe en el `.env`. Las variables antiguas se eliminan de `config/settings.py` y de `.env.example`, y si siguen en el `.env` de un owner simplemente se ignoran.
      - No hay compatibilidad con V1.
      - El usuario avisará en el changelog de que, antes de actualizar, cada owner guarde sus valores actuales para meterlos a mano en el backoffice.
      - Inventario de variables en B-064.
    - (32d) Recarga en caliente, decidido:
      - Cada proceso (API, worker, hijos del supervisor) mantiene la configuración en memoria. Las lecturas del código no tocan MySQL.
      - Se recarga desde MySQL:
        - al arrancar;
        - al recibir una señal por NATS core (`cliponomicon.signals.settings.<módulo>`), releyendo solo esa sección;
        - cada 60 s como plan B.
      - La señal es técnica y va directa a todos los procesos, sin pasar por el orquestador.
      - La mayoría de cambios se aplican al momento. Los que afectan a un trabajo en curso (p. ej. hilos de FFmpeg) se aplican en el siguiente trabajo.

### Funcionalidad de V2 con decisiones pendientes

33. ~~Vistos (RF-02).~~ Decidido:
    - El visto lo dispara el frontend con una llamada explícita al empezar la reproducción. No se usa `/stream`, porque no lleva autenticación y llega en peticiones parciales.
    - Rutas:
      - `POST /videos/{id}/views`: registra la visualización con origen y dispositivo;
      - `PUT /videos/{id}/seen` y `DELETE /videos/{id}/seen`: marcado y desmarcado manual;
      - `POST /videos/seen`: marcado masivo, con una lista de ids o «todos».
    - Los listados incluyen `seen` y `seen_at` solo para usuarios autenticados.
    - Contrato a entregar al equipo de frontend.
34. ~~Comentarios (RF-06.2).~~ Decidido:
    - Quién puede comentar lo decide la ACL (acción «interactuar»).
    - El autor puede editar y borrar sus comentarios.
    - El propietario del clip puede borrar cualquier comentario de su clip, pero no editarlo.
    - Los admins pueden borrar cualquier comentario, pero no editarlo.
    - Nadie edita comentarios ajenos.
    - Las ediciones se marcan como «editado» con fecha.
    - Borrado lógico: el comentario se muestra como «comentario eliminado», sin texto, y se registra quién lo borró.
35. ~~Clipeadores (RF-05).~~ Decidido:
    - Si hay empate en la categoría estrella, gana la del clip más reciente del clipeador.
    - Al borrar su último clip, el perfil no se elimina: se oculta del listado, con contador a 0 y categoría estrella vacía, y reaparece solo al subir otro clip.
    - Si se borra el clip estrella, queda vacío hasta que el usuario elija otro; no se reasigna automáticamente.
36. ~~Miniatura (RNF-11).~~ Decidido:
    - Instante en segundos con decimales (`at_seconds`), validado entre 0 y la duración del vídeo.
    - Rutas (propietario y admins):
      - `PUT /videos/{id}/thumbnail` con `{"at_seconds": …}` o con una imagen subida;
      - `DELETE /videos/{id}/thumbnail` para volver a la de por defecto.
    - Imágenes subidas: JPEG, PNG o WebP, con tamaño máximo configurable. El worker las normaliza a un formato y tamaño estándar, lo que elimina los metadatos (EXIF/GPS) y el contenido extraño.
    - La miniatura anterior se mantiene hasta que la nueva esté lista.
    - Instante por defecto: 0 s (primer fotograma, como pide V2), configurable en el backoffice.
    - Son trabajos nuevos del worker (`jobs.media.thumbnail.extract` y `jobs.media.thumbnail.normalize`), coordinados por el orquestador en un flujo «cambio de miniatura». Están en `docs/notes/events.md`.
37. ~~Carrusel (RNF-07).~~ Decidido:
    - La selección diaria es completamente aleatoria entre los clips completamente públicos, sin semilla.
    - Con menos de 5 clips públicos se muestran los que haya (0–4), sin repetir. Con 0, la lista sale vacía.
    - Si se pierde Redis, se recalcula con una selección nueva; se acepta que cambie a mitad del día.
    - Al leer el carrusel se filtran los clips que ya no son completamente públicos o se han borrado. No se recalcula hasta el día siguiente.
38. ~~Backups (RF-08).~~ Decidido (38a, 38b y 38c):
    - (38a) Decidido:
      - Configuración independiente por tipo:
        - base de datos: diaria y 14 copias por defecto;
        - vídeos: semanal y 4 copias por defecto.
      - Cada tipo es una tarea programada (decisión 21).
      - Vídeos incrementales: la primera copia es completa y las siguientes copian solo lo nuevo y registran lo borrado.
      - Destinos: lista de destinos con nombre y carpeta, gestionada en el backoffice. Cada carpeta debe estar montada en el contenedor `worker`, lo que se documenta para el owner y para devops.
      - Cada tipo elige su destino y puede cambiarlo cuando quiera. Al cambiar de destino, la primera copia de vídeos en el nuevo es completa, para que cada destino sea autosuficiente.
      - Registro de copias en MySQL:
        - tipo, fecha, destino y ruta exacta;
        - tamaño y checksum;
        - estado;
        - la copia emparejada del otro tipo.
      - Se puede restaurar cualquier copia registrada, esté en el destino que esté, y retomar un destino antiguo.
    - (38b) Decidido: formatos.
      - Base de datos: volcado nativo del motor, comprimido, detrás de un puerto `DatabaseBackupTool` con un adaptador por motor (p. ej. `mysqldump` o `mariadb-dump` → `.sql.gz`; `pg_dump` para PostgreSQL). El adaptador se elige según el motor configurado. Se hace en caliente, sin bloquear, y los secretos van cifrados (32b).
      - Vídeos: ficheros normales, sin comprimir ni empaquetar, con la misma estructura de carpetas, más un `manifest.json` por copia (ficheros, checksums y, en las incrementales, los borrados).
      - Destinos remotos (S3, SFTP): más adelante. Por ahora se usan carpetas montadas.
    - (38c) Decidido: restauración por comando, no desde el backoffice.
      - El backoffice lista las copias y muestra el comando exacto para restaurar cada una.
      - Comando `app restore <copia>`: la copia se indica por id del registro o por ruta. Con la ruta se lee el `manifest.json`, lo que sirve si se ha perdido la base de datos.
      - Pasos:
        1. modo mantenimiento (la API responde «en mantenimiento» y los workers no cogen trabajos);
        2. verificar checksums y abortar antes de tocar nada si fallan;
        3. restaurar la base de datos con el adaptador del motor;
        4. restaurar los vídeos (completa más incrementales en orden);
        5. aplicar migraciones si la copia es de una versión anterior;
        6. salir de mantenimiento.
      - Pide confirmación escribiendo el nombre de la instancia.
39. ~~Importación y exportación (RF-09).~~ Decidido:
    - Formato neutro: JSON Lines comprimido por tabla, con un manifest y la versión del esquema. Sirve también para mudarse de motor (B-096).
    - Cada módulo exporta e importa lo suyo desde su `public.py`.
    - Componentes:
      - Usuarios: cuentas, roles y hashes de contraseña.
      - Catálogo: categorías, tags y juegos de Steam.
      - Clips: metadatos y asignaciones, sin los ficheros de vídeo.
      - Interacciones: favoritos, reacciones, comentarios y vistos.
      - Acceso: reglas ACL y enlaces temporales.
      - Configuración: sin secretos.
    - Nunca se exporta:
      - lo técnico o temporal: sesiones, outbox, `processed_messages`, flujos y registro de backups;
      - las proyecciones, como `clippers`, que se reconstruyen.
    - Dependencias:
      - Al exportar, el backoffice propone marcar las partes necesarias, que se pueden desmarcar.
      - Al importar, el orden se resuelve automáticamente.
    - Reglas al importar:
      - si un elemento ya existe (mismo UUID), se salta;
      - un clip sin propietario queda como «Anónimo»;
      - las categorías o tags inexistentes se quitan del clip;
      - las interacciones de usuarios o clips inexistentes se saltan.
      - Al terminar se genera un informe con lo importado, lo saltado y lo quitado.
40. ~~Fusión de cuentas (RNF-01).~~ Decidido:
    - Clips, comentarios y enlaces temporales: se reasignan a la cuenta superviviente.
    - Favoritos duplicados: se conserva uno.
    - Vistos duplicados: se conserva uno, con la primera fecha de visualización y la última.
    - Reacciones: unión sin repetir emoji. Si se supera el máximo por usuario y clip, se quedan las más recientes.
    - Reglas ACL en conflicto: gana el bloqueo. El comparador del backoffice avisa de los choques antes de confirmar.
    - Clip estrella: el de la superviviente o, si no tiene, el de la otra.
    - Ejecución:
      - `accounts` emite `accounts.users.merged` (superviviente y eliminada);
      - el orquestador ordena a cada módulo (`videos`, `interactions`, `access`, `clippers`…) reasignar lo suyo con sus reglas;
      - es un flujo visible y reintentable.
41. **MultiPOV (RF-04).** Aplazado a V2.1, a debatir más adelante. Propuesta de partida, no decidida:
    - preferencia por usuario («siempre», «con mi aprobación» o «nunca»), con «con mi aprobación» por defecto;
    - hace falta poder ver el clip para usarlo, y el dueño puede ver dónde se usa y retirarlo;
    - el orquestador coordina las aprobaciones;
    - render con `jobs.multipov.render`.
42. **Modo demo (RNF-04).** Aplazado a V2.1. Antes de definir qué se limita, hay que decidir el uso: escaparate público con reinicio de datos, instancia de pruebas para un owner o ambos.
43. ~~Discord (RNF-09).~~ Decidido:
    - `GET /share/{id}` (backend) devuelve un HTML mínimo con etiquetas Open Graph (`og:title`, `og:image`, `og:video` con mp4 directo) y redirige a las personas a la página del clip en el frontend.
    - El vídeo se entrega con `X-Accel-Redirect` solo si el clip lo pueden ver los anónimos y tiene permitida la acción «insertar». Si no, la tarjeta es genérica («Clip privado»), sin revelar el título.
    - Se añade la acción «insertar» a la ACL (amplía la decisión 27a).
    - Primero, una prueba real con Discord para confirmar la reproducción, los límites y los formatos, antes de construirlo entero.
44. ~~Rol por grupo OIDC (B-038).~~ Decidido:
    - Opción del backoffice «quién decide el rol de las cuentas SSO»:
      - «Cliponomicon» (por defecto): el grupo solo se aplica al crear la cuenta, y después el rol se gestiona a mano;
      - «el proveedor»: se recalcula en cada login.
    - Al superusuario nunca se le baja el rol automáticamente.
    - Si un login baja el rol de alguien, se revocan sus sesiones.

### Backoffice

45. ~~Contrato de metadatos del backoffice.~~ Se diseña aparte, en `docs/notes/backoffice.md`, junto con las pantallas y vistas. Aquí solo se decide qué datos y acciones expone el backend.
