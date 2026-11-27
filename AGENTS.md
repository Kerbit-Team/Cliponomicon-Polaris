# AGENTS.md

Instrucciones para agentes (cualquier LLM o herramienta: Claude Code, Codex, Gemini, Cursor, etc.) que trabajen en este repositorio.
Leer este archivo y `.agents/` antes de cambiar código.

## Qué es

Backend de **Cliponomicon Polaris** (repositorio `polaris`; antes se llamaba SpiderShare): API para subir,
procesar y compartir clips de vídeo de juegos, con usuarios y roles, categorías ligadas a
Steam/SteamGridDB, favoritos, reacciones y un backoffice de operación.

- API: FastAPI + SQLAlchemy 2 + Alembic + MySQL 8.4.
- Procesado asíncrono: Redis 7 + RQ, worker `jaimito_worker`, FFmpeg/ffprobe.
- Backoffice: Mateu (`mateu-ui`), servido por la API en `/backoffice`; pantallas en `entrypoints/backoffice.py` de cada módulo.
  El backoffice viejo (React, `backoffice/`) se borró el 2026-11-25.
- Despliegue: Docker Compose (dev, producción y producción con Nginx + Certbot).

## Alcance

Este equipo se encarga del **backend**. La CI/CD (Jenkins) y la infraestructura de despliegue son de devops:
el backend deja en el repo los comandos y configuraciones necesarios (tests, import-linter, Dockerfile, compose)
para que devops los integre.

## Documentación

| Documento | Contenido |
| --- | --- |
| `.agents/architecture.md` | Capas, módulos, flujos (subida, procesado, auth/OIDC), modelo de datos, almacenamiento. |
| `.agents/api.md` | Inventario completo de endpoints con nivel de acceso. |
| `.agents/development.md` | Entorno, comandos, tests, migraciones, Docker, CI. |
| `.agents/session-notes.md` | Estado actual, deudas detectadas y notas de continuidad entre sesiones. |
| `.agents/personas/` | Roles de trabajo (architect, backend, media-worker, frontend, qa, security, devops, reviewer). Ver su `README.md`. |
| `README.md` | Documentación de usuario/operación (parcialmente desactualizada, ver session-notes). |
| `.agents/events.md` | Catálogo de eventos de dominio (convenciones y eventos definidos). |
| `.agents/backoffice.md` | Diseño del backoffice (pantallas, vistas, contrato de metadatos), separado de la lógica del backend. |
| `.agents/backlog.md` | Backlog único priorizado (ids `B-NNN`). |
| `CHANGELOG.md` | Historial de versiones. |

## Flujo de trabajo

> **En transición (2026-11-27).** La documentación de agentes se está reorganizando como en el
> frontend; el plan y su estado están en `docs/plans/2026-11-27-agentes-como-sirius.md`.
> Los planes ya se guardan en `docs/plans/` (plantilla `_plantilla.md`), todo se ejecuta con
> `./run` (`./run help`), y el trabajo llega a `develop` por una MR que abre el agente con
> `./run mr` y que revisa y mergea el usuario. Donde lo de abajo diga otra cosa, vale esto.

1. Al empezar: leer este fichero, `.agents/session-notes.md` y, si se va a planificar, `.agents/backlog.md`.
2. Ideas, bugs y deudas nuevas se apuntan en `.agents/backlog.md`, no en otros ficheros.
3. Todo trabajo no trivial se planifica antes con la persona `architect`, en la conversación con el usuario.
   El plan se guarda en `docs/plans/` cuando no cabe en una sesión. No se implementa hasta que el usuario aprueba el plan.
4. Implementación usando las personas que correspondan (`.agents/personas/`) y revisión con `reviewer`
   antes del commit.
5. Al cerrar: marcar los elementos en el backlog, actualizar la documentación afectada y `.agents/session-notes.md`.
6. Todo es local: no se usan issues ni milestones de GitLab.

## Comandos habituales

```bash
# Tests rápidos (los que debe ejecutar la CI): sin red ni servicios; los `db` usan un SQLite temporal
DATABASE_URL="sqlite+pysqlite:///:memory:" SECRET_KEY=test python -m pytest -m "unit or http or db"

# Normas de dependencias entre módulos y capas (también las debe ejecutar la CI)
lint-imports

# Stack de desarrollo completo (API con --reload y backoffice en /backoffice, worker, MySQL, Redis)
docker compose -f docker-compose.dev.yml up --build

# Nueva migración (dentro del contenedor api)
docker compose -f docker-compose.dev.yml exec api alembic revision --autogenerate -m "describe change"

# Comando de administración (generate-key, create-superuser, reset-password); fuera de Docker: python -m app
docker compose -f docker-compose.dev.yml exec api app --help

```

`config/settings.py` exige `DATABASE_URL` y `SECRET_KEY`; sin ellas ni siquiera se importa la app.

## Arquitectura en una línea por capa

Módulos (tras la fase 0): `accounts` (usuarios, auth, OIDC), `videos` (el clip), `media` (ficheros, FFmpeg, cola,
procesado), `catalog` (categorías y tags), `interactions` (favoritos y reacciones), `settings` (configuración editable desde el backoffice),
`steam` y `admin` (se retira en el 1.10).
`app/shared` solo tiene lo genérico: db, unidad de trabajo, `Actor`, logging e idempotencia; no depende de ningún módulo.

Cada módulo de `app/modules/<modulo>/` sigue una arquitectura hexagonal ligera:

- `domain/`: dataclasses, enums, reglas de permisos puras y puertos (`ABC`). Sin FastAPI ni SQLAlchemy.
- `application/`: casos de uso (`UploadVideo`, `LoginUser`, …) con método `execute`; reciben puertos (y el `UnitOfWork`) por constructor.
- `entrypoints/`: las interfaces del módulo: routers FastAPI y schemas Pydantic (con la traducción de errores a `HTTPException`),
  órdenes de consola (`cli.py`) y pantallas del backoffice (`backoffice.py`, Mateu, con `@eyes_only` por rol). Todas llaman a los mismos casos de uso.
- `infrastructure/`: modelos SQLAlchemy, mappers modelo↔dominio, repositorios, clientes externos, cola RQ.
- `wiring.py`: funciones `get_*` para `Depends` que construyen adaptadores concretos.

Detalle y excepciones (p. ej. `admin` no tiene `domain/` ni `application/`) en `.agents/architecture.md`.

## Convenciones

- Python 3.12, tipado con `X | None`, dataclasses en dominio, Pydantic v2 en entrypoints.
- Los casos de uso lanzan excepciones propias (`VideoNotFoundError`, `InvalidCredentialsError`…);
  la traducción a HTTP vive en las rutas (`_map_video_error`, etc.). No lanzar `HTTPException` desde `application/`.
- Unidad de trabajo: los repositorios no hacen `commit` (usan `flush_changes`). Guarda quien orquesta: el caso de uso
  recibe un `UnitOfWork` y llama a `commit()`; si no hay caso de uso, la ruta pide `get_unit_of_work` de `app/shared/wiring.py`.
  Lo que no se puede deshacer (ficheros, cola, avisos) va después del `commit`. Excepciones: idempotencia y auditoría de `admin`.
- Identidad en las rutas: fuera de `accounts` y `admin`, usar `get_current_actor` y variantes de `app/shared/wiring.py`,
  que devuelven un `Actor` (id, rol). No importar `User` ni `accounts.wiring` desde otros módulos.
- Parámetros de funcionamiento (límites, integraciones, claves): no van al `.env`. Se declaran como campo de la sección
  de configuración del módulo (clase `SettingsSection` en su `public.py`, registrada en `app/bootstrap/settings_sections.py`)
  y se leen con `read_settings(Seccion)` en cada uso, no al importar. Detalle en `.agents/architecture.md` › Configuración persistida.
- Nuevas dependencias externas: definir puerto en `domain/ports.py`, adaptador en `infrastructure/`
  o `app/shared/infrastructure/providers/`, y proveer `get_*` en `wiring.py` para poder sustituirlo en tests.
- Logging con `get_logger(__name__)` y formato `clave=valor` en el mensaje; el contexto
  (request_id, usuario, job, video) lo añaden contextvars automáticamente. No registrar secretos ni tokens.
- Mensajes de commit: estilo Conventional Commits (`feat:`, `refactor:`, `fix:`), en inglés.
- Textos de UI del backoffice y documentación en castellano; código e identificadores en inglés.

## Límites entre módulos (import-linter)

- Las normas están en `.importlinter` y se comprueban con `lint-imports`:
  - desde fuera de un módulo solo se usa su `public.py`;
  - `shared` no depende de ningún módulo;
  - capas `entrypoints` → `wiring` → `infrastructure` → `application` → `domain`;
  - las rutas no usan `infrastructure` directamente;
  - `domain` no usa FastAPI ni SQLAlchemy.
- Excepciones:
  - Los imports que hoy incumplen están en `ignore_imports`, marcados B-086. **La lista solo puede reducirse**: al arreglar uno se borra su línea, y no se añaden excepciones nuevas sin acordarlo con el usuario. Única salvedad: las dependencias que ya existían y salen a la luz al separar un módulo en un paso aprobado de la reorganización; se marcan con el paso que las destapó (p. ej. `B-086 0.4`).
  - `app.bootstrap` y los `wiring.py` pueden importar cualquier módulo, porque montan las piezas.
- Cada carpeta de `app/` debe tener `__init__.py`; sin él, import-linter no la ve.

## Tests

- `tests/fakes.py` contiene dobles en memoria de todos los puertos; `tests/factories.py` crea entidades.
- Tests HTTP: fixture `app` + `client` de `tests/conftest.py`, y `app.dependency_overrides[get_x] = lambda: fake`.
- Marcar cada test con `@pytest.mark.unit`, `@pytest.mark.http`, `@pytest.mark.db` o `@pytest.mark.integration`.
  - `db`: repositorios y transacciones contra un fichero SQLite temporal con claves foráneas activadas (`tests/db/conftest.py`).
  - La CI debe ejecutar `unit or http or db`; los `integration` requieren servicios reales (p. ej. `REDIS_INTEGRATION_URL`).
- Todo cambio de contrato HTTP debe venir con test HTTP actualizado.

## Checklist al cambiar

- Modelos SQLAlchemy → migración Alembic nueva en `migrations/versions/` (revisar el autogenerate: MySQL); un módulo de modelos nuevo se registra en `app/bootstrap/models.py`.
- Variables de entorno (solo arranque y conexión) → `config/settings.py`, `.env.example` y `README.md`.
- Ajustes del owner → campo en la sección del módulo (`public.py`), registrada en `app/bootstrap/settings_sections.py`;
  la tabla «Ajustes disponibles» del `README.md`; y un test con el fixture `configure`.
- Endpoints → schemas, tests HTTP, `.agents/api.md` y tipos/servicios del backoffice si los consume.
- Procesado de vídeo → probar el ciclo `pending → processing → ready|failed` y `/stream`, `/thumbnail`, `/download`.
- Al terminar una sesión de trabajo relevante, actualizar `.agents/session-notes.md`.

## Privacidad y Git

- No publicar en el repositorio datos personales ni de infraestructura: IPs internas, hostnames,
  dominios privados, usuarios SSH, credenciales, URLs de webhooks ni secretos OIDC.
  Usar `example.com` y placeholders en ejemplos y en `.env.example`.
- `.env`, `stack.env` y `settings.env` están en `.gitignore`; nunca añadirlos. Revisar el diff antes de cada commit/push.
- Commits libres en la rama de la tarea; push solo cuando el usuario lo pide (dicho una vez vale para esa rama).
  Ramas: `main` (estable) y `develop` (integración); nada va directo a ninguna de las dos. El agente nunca mergea.
- `settings.env` (token de GitLab para `./run mr`) está en `.gitignore`; el token no se imprime ni se pega en el chat.
