# Arquitectura

## Visión general

Este documento describe la arquitectura **actual** (rama `develop`) en lo que es común a todos los
módulos. Lo propio de cada módulo, con sus flujos en Mermaid, está en su `AGENTS.md`
(`app/modules/<módulo>/AGENTS.md`, y los de `app/shared/`). Las decisiones de V2 están en
[decisions.md](decisions.md); el plan de fases, en
[docs/plans/2026-11-24-fases-v2.md](../plans/2026-11-24-fases-v2.md); lo que falta, en el
[backlog](backlog.md).

- `api` y `worker` usan la misma imagen (`Dockerfile`, Python 3.12 slim + FFmpeg) y deben montar
  el **mismo volumen** de vídeos (`VIDEO_STORAGE_PATH`, por defecto `/app/storage/videos`).
- Al arrancar, `api` ejecuta `alembic upgrade head` y después Uvicorn. Si no hay `super_admin`, avisa en los logs
  y arranca igual; se crea con `app create-superuser` (ver [Comando `app`](#comando-app), abajo).
- El backoffice (Mateu) lo sirve la propia `api` en `/backoffice`; no hay contenedor aparte. El viejo (React, `backoffice/`)
  se borró el 2026-11-25.

## Dónde está cada parte

| Parte | Notas |
|---|---|
| Unidad de trabajo, auditoría, candado distribuido | [app/shared/AGENTS.md](../../app/shared/AGENTS.md) |
| Eventos, outbox, bus NATS, relay, ejecutor de trabajos | [messaging/AGENTS.md](../../app/shared/infrastructure/messaging/AGENTS.md) |
| Supervisor y escalado del rol worker | [workers/AGENTS.md](../../app/shared/infrastructure/workers/AGENTS.md) |
| ACL: quién puede ver, descargar, interactuar o insertar cada clip | [access](../../app/modules/access/AGENTS.md) |
| Autenticación, roles, OIDC | [accounts](../../app/modules/accounts/AGENTS.md) |
| Copias de seguridad: destinos, copias de la base y de vídeos, registro, retención, borrado a mano y `app restore` | [backups](../../app/modules/backups/AGENTS.md) |
| Modo mantenimiento: la marca en NATS, el 503 de la API y la pausa de los workers | [messaging/AGENTS.md](../../app/shared/infrastructure/messaging/AGENTS.md) |
| Visibilidad, subida, estados de un vídeo | [videos](../../app/modules/videos/AGENTS.md) |
| Procesado, entrega y almacenamiento de ficheros | [media](../../app/modules/media/AGENTS.md) |
| Orquestador, scheduler, acciones sobre flujos | [orchestration](../../app/modules/orchestration/AGENTS.md) |
| Configuración persistida | [settings](../../app/modules/settings/AGENTS.md) |
| Steam y SteamGridDB | [steam](../../app/modules/steam/AGENTS.md) |
| Categorías y tags · favoritos y reacciones | [catalog](../../app/modules/catalog/AGENTS.md) · [interactions](../../app/modules/interactions/AGENTS.md) |
| Diseño del backoffice | [backoffice.md](backoffice.md) |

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
    backups/   copias de seguridad (B-080): domain (Destination, BackupCopy, retención, puertos de volcado y de
               carpeta, manifest y cadenas de vídeos, reglas del borrado a mano), application (ManageDestinations,
               CheckDestinationFolder, BackupDatabase, BackupVideos, ManageCopies, RemoveCopies, PrepareRestore,
               RestoreVideos, KeepBackupRecord), infrastructure
               (tablas backup_destinations y backup_copies, MysqlDumpTool, LocalBackupStorage), entrypoints
               (backoffice: «Destinos de copias», «Copias de seguridad»), public (BackupSettings, eventos y órdenes)
    catalog/   domain (VideoCategory, VideoTag, puertos), infrastructure (tablas video_categories y
               video_tags), entrypoints (catalog_routes: /category/*, tag_routes: /tags/*)
    interactions/ domain (VideoFavorite, VideoReaction, InteractionRepository), application (FavoriteVideo,
               ReactToVideo), infrastructure (tablas video_favorites y video_reactions), entrypoints (/interactions/*),
               public (InteractionsSettings)
    settings/  configuración persistida: domain (SettingsSection, valores, cambios, puertos), application
               (SectionRegistry, SettingsStore, UpdateSettings, RestoreSetting), infrastructure (tablas
               setting_values y setting_changes, cifrado Fernet), entrypoints (backoffice: formulario e historial
               generados por sección), public (SettingsSection, Field, SecretStr, read_settings, register_sections)
    media/     domain (variantes, errores y estado de procesado, puertos de almacenamiento y FFmpeg, órdenes),
               application (ProcessVideo y los manejadores de sus órdenes), infrastructure (tablas video_variants y
               video_processing_errors, LocalVideoStorage, FfmpegVideoTranscoder, aviso a Discord), entrypoints (ficheros:
               /videos/{id}/download|stream|thumbnail, /clip/*, /videos/{id}/processing/retry)
    videos/    domain, application (casos de uso), entrypoints (/videos/*); conserva las tablas de
               asignación clip↔categoría y clip↔tag, y las columnas de procesado de `videos`
    steam/     domain (SteamGame), application (upsert), entrypoints (juegos públicos de un perfil)
    admin/     entrypoints + infrastructure (read model); `worker_events` vive en media desde el 1.3c-3
  shared/
    domain/actor.py          Actor (id, rol), Role y rangos de rol
    domain/audit.py          Puerto AuditLog y AuditEntry (quién hizo qué)
    wiring.py                get_idempotency_repository, get_audit_log; puerto de identidad (get_current_actor y variantes)
    infrastructure/
      audit.py               AuditEntryModel (tabla admin_audit_entries) y SqlAlchemyAuditLog
      db/                    Base declarativa, engine, SessionLocal, get_db
      idempotency.py         Modelo + repositorio de Idempotency-Key
      logging.py             contextvars, filtros (contexto, redacción de secretos), formato pretty/json
      providers/
        steam/               SteamClient (Web API), SteamGridDbClient
migrations/versions/         Alembic (MySQL)
```

### Capas por módulo

| Capa | Responsabilidad | Depende de |
| --- | --- | --- |
| `domain` | Entidades (dataclasses), enums, reglas puras (`can_edit_video`, `can_manage_user`…), puertos `ABC` | nada del framework |
| `application` | Casos de uso con `execute(...)`, comandos/queries como dataclasses frozen, errores de aplicación | `domain` |
| `entrypoints` | Routers, schemas Pydantic, normalización de entrada, mapeo error→HTTP | `application`, `wiring` |
| `infrastructure` | Modelos SQLAlchemy, mappers, repositorios, clientes HTTP | `domain` |
| `wiring.py` | Fábricas `get_*` para `Depends` (punto de sustitución en tests) | todas |

Desviaciones a tener en cuenta:

- Algunas rutas resuelven lógica que podría ser caso de uso y por eso hacen ellas el `commit`: idempotencia
  y compensación de la subida en `videos/entrypoints/routes.py`, categorías y tags en `catalog`, usuarios en
  `accounts/entrypoints/user_routes.py`, reintento en `media/entrypoints/routes.py`. La cookie del refresh token se pone y se borra en
  `accounts/entrypoints/auth_routes.py`; las sesiones son casos de uso (`accounts/application/sessions.py`).
- Fuera de `accounts`, la identidad llega como `Actor` (id, rol) desde `app/shared/wiring.py`; ver
  [accounts/AGENTS.md](../../app/modules/accounts/AGENTS.md).
- Cruces entre módulos que siguen ahí (hallazgos de la fase 0, todos en el backlog):
  - `media` escribe las columnas de procesado de `videos` (B-101) y `interactions`, su `favorite_count` (B-098);
  - «Mis favoritos» cruza tablas de `interactions` y `videos` (B-099);
  - `videos` lee el nombre del dueño de la tabla `users` (B-104).
- `steam` es usado desde `catalog/entrypoints/catalog_routes.py` (SteamGridDB) vía `steam/wiring.py`.

## Backoffice (Mateu)

Lo sirve la propia API bajo `/backoffice`; cada módulo pone sus pantallas en `entrypoints/backoffice.py`.
Detalle, login y diagrama en `docs/notes/backoffice.md` › Cómo está hecho.

## Comando `app`

- `app/__main__.py` → `app/bootstrap/cli.py` (`argparse`). La imagen instala `/usr/local/bin/app`, que ejecuta `python -m app`.
- `generate-key` vive en `bootstrap` y no carga `config.settings`, para poder usarse antes de tener `.env`.
- Cada módulo registra sus órdenes desde su `entrypoints/cli.py` (hoy solo `accounts`: `create-superuser`, `reset-password`).
  Usan casos de uso normales (`CreateSuperuser`, `ResetPassword`) sobre una sesión propia que abre `accounts/wiring.py`
  (`open_console_commands`), porque fuera de una petición no hay `Depends`.
- El aviso de arranque sin `super_admin` es el `lifespan` de `app_factory.py` (`warn_if_no_superuser`); un error de base de
  datos ahí se registra y no impide arrancar.
- `reset-password` cierra todas las sesiones del usuario (1.9a, decisión 31).
- Las órdenes que juntan varios módulos viven en `bootstrap`: `worker_cli.py`, `media_cli.py` y `restore_cli.py`
  (`app restore` y `app maintenance`, B-080). `run_restore` recibe sus pasos (`RestoreSteps`) para probar el orden sin
  NATS ni MySQL.

## Modelo de datos

| Tabla | Contenido |
| --- | --- |
| `users` | Cuenta, rol, `auth_provider` (local/oidc), claims OIDC (`oidc_subject`, email, nombre, grupos JSON en texto), avatar BLOB, `last_login_at`. |
| `access_rules` | Reglas de la ACL (B-068): sujeto, efecto, acción y alcance como tipo + id, quién la creó y cuándo. Una por sujeto, acción y alcance. Sin claves ajenas (`access/AGENTS.md`). |
| `auth_sessions` | Una por inicio de sesión: usuario (se borra con él), user agent, «Recuérdame», hash del refresh token vigente y del anterior, espera de canje OIDC y hash del código canjeado, cliente (`api` o `backoffice`), creación, última renovación, último uso, caducidad, tope y revocación con su motivo (1.9a). |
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
| `backup_destinations` | Carpetas donde el worker escribe las copias (B-080): nombre único, ruta absoluta, marcas «Para la base» y «Para vídeos» (un destino por tipo como mucho) y la última comprobación del worker. |
| `backup_copies` | Registro de copias: tipo, destino (id y nombre, sin clave ajena), ruta absoluta, estado `running`/`completed`/`failed`, inicio y fin, tamaño, SHA-256, error, `paired_id` (una copia de vídeos y el volcado de la base que hace antes se apuntan entre sí) y `chain_id` (la cadena de una copia de vídeos: la completa y sus incrementales). |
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
- `worker_events` y la auditoría se consultan en el backoffice («Eventos del worker», «Auditoría»). El router `admin`
  que también los servía se retiró en el 1.10.
- `worker_events` es de `media` desde el 1.3c-3: puerto `WorkerEventLog` (`media/domain/operations.py`), casos de uso
  en `media/application/worker_events.py` y adaptador `SqlAlchemyWorkerEventLog`. Solo guarda lo histórico del
  worker de RQ y de las acciones del router `admin` retirado; se retira con B-134.

## Despliegue

| Fichero | Uso |
| --- | --- |
| `docker-compose.dev.yml` | Código montado, `--reload`, puerto de la API publicado en `0.0.0.0`. |

Los compose de producción los construye devops (B-092).

Contenedores `polaris_*` y `supervisor` en la red `polaris_network`; volúmenes `mysql_data` y `video_storage`.

El compose lee `stack.env` (Portainer) y `.env` si existen.

## Flujos comunes

Diagramas del comportamiento de `develop` a 2026-11-24 (tras la fase 0). Si el código cambia, actualizar el diagrama correspondiente.
Los flujos de cada módulo están en su `AGENTS.md`. Los dos primeros están desfasados desde la fase 1 (B-133).

### 1. Servicios y conexiones

```mermaid
flowchart LR
    subgraph Clientes
        FE["Frontend público<br/>(otro repositorio)"]
        BO["Navegador<br/>backoffice Mateu"]
        DC["Discord<br/>(abre /clip)"]
    end

    NGX["proxy TLS<br/>(compose de devops)"]

    subgraph Stack["Docker Compose"]
        API["api<br/>FastAPI + Uvicorn :8000<br/>migraciones al arrancar<br/>backoffice Mateu en /backoffice"]
        WK["supervisor (app worker)<br/>outbox, orquestador, trabajos + FFmpeg"]
        DB[("mysql 8.4")]
        NT[("nats<br/>JetStream")]
        RD[("redis 7<br/>caché de la ACL")]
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
    DC -->|GET /share/id y su mp4| NGX
    NGX -->|/ y /backoffice| API

    API -->|SQLAlchemy / PyMySQL| DB
    API -->|lee y escribe ficheros| VOL
    API -->|code ↔ tokens, JWKS| KC
    API -->|GetOwnedGames, ResolveVanityURL| ST
    API -->|search, games, grids| SG

    WK -->|eventos y órdenes| NT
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
- `app/workers` usa la `infrastructure` de otros módulos.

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
