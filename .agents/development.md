# Desarrollo

## Requisitos

- Docker + Docker Compose (camino recomendado), o bien:
- Python 3.12, MySQL 8.4, Redis 7 y FFmpeg/ffprobe en el `PATH` para ejecutar sin Docker.
- Node 20 para el backoffice fuera de Docker.

## Configuración

```bash
cp .env.example .env
```

Variables mínimas para que la app importe: `DATABASE_URL` y `SECRET_KEY`. El resto tiene valores por
defecto en `config/settings.py`. `ENCRYPTION_KEY` solo hace falta para guardar ajustes secretos.
Sesiones, OIDC, CORS, límites, procesado, Discord y Steam se configuran en el backoffice (Configuración), no en el `.env`.

Los parámetros que ya se editan en el backoffice (módulo `settings`) no están en el `.env`. En los tests, el fixture
`stored_settings` de `tests/conftest.py` (automático) aísla el almacén de configuración: sin nada guardado, cada test ve
los valores por defecto. Para probar otro valor, usar el fixture `configure`:
`configure(UploadSettings, max_size_mb=1)` (los secretos se pasan en claro y se cifran solos).

`.env` y `stack.env` no se versionan. `.env.example` debe contener solo placeholders.

## Stack completo con Docker

```bash
docker compose -f docker-compose.dev.yml up --build
docker compose -f docker-compose.dev.yml logs -f api worker
docker compose -f docker-compose.dev.yml exec api sh
docker compose -f docker-compose.dev.yml down
```

- API: `http://localhost:8000` (OpenAPI en `/docs`). Backoffice (Mateu): `http://localhost:8000/backoffice/`.
- El código está montado en `/app`; Uvicorn recarga con cambios en `app/` y `config/`.
- **El worker no recarga**: reiniciar `worker` tras cambiar código de procesado
  (`docker compose -f docker-compose.dev.yml restart worker`).
- En dev los puertos se publican en `0.0.0.0` (accesibles desde la red local).

## `./run`

`./run` es la entrada de todos los comandos (`./run help`). Los tests, `lint-imports` y ruff van en
`.venv`, que `./run` crea con Python 3.12 y reinstala solo cuando cambia `requirements/`. El
stack, en Docker. **`./run check` es lo que pasa antes de una MR**: documentación
(`tools/check_agents_md.sh`), `lint-imports`, `ruff check` y `pytest -m "unit or http or db"`.

`./run mr create|update|show|comments` gestiona la MR de la rama actual. Necesita `settings.env` en
la raíz (ignorado por git), con `GITLAB_URL` (la raíz de la instancia, sin la ruta del proyecto) y
`GITLAB_TOKEN`: un token detallado sobre el proyecto con *Merge Request* en lectura y escritura.
El push no usa este token, sino la credencial de git del equipo.

## Sin Docker

```bash
python3.12 -m venv .venv && source .venv/bin/activate
pip install -r requirements/dev.txt
alembic upgrade head
uvicorn run:app --reload --no-access-log
python -m app.workers.video_processing   # en otra terminal
```

Ajustar `DATABASE_URL`, `REDIS_URL=redis://localhost:6379/0` y `VIDEO_STORAGE_PATH=./storage/videos`.

## Tests

```bash
DATABASE_URL="sqlite+pysqlite:///:memory:" SECRET_KEY=test python -m pytest -m "unit or http or db"
python -m pytest tests/http/test_video_routes.py -k idempotency   # subconjunto
```

- `unit`: lógica pura con fakes. `http`: `TestClient` con `dependency_overrides`. `db`: repositorios y transacciones contra un fichero SQLite temporal (`tests/db/`). `integration`: servicios reales.
- Ejecutor de trabajos (1.6b): servicio `jobs` (`app worker jobs`); pueden correr varios. Sus logs llevan `worker=jobs`
  y el `job_id`. Sin él, los flujos se quedan con el paso enviado hasta que vence el tiempo sin respuesta.
- Supervisor (1.7a): `app worker` arranca todo el rol worker. Hasta el 1.7c, el compose de desarrollo sigue con los
  servicios sueltos `relay`, `orchestrator` y `jobs`; para probar el supervisor:
  `docker compose -f docker-compose.dev.yml run -d --name <nombre> --no-deps api app worker`. Sus logs llevan
  `worker=supervisor`, `outbox_relay`, `orchestrator` y `jobs-<n>` para cada hijo.
- Scheduler (1.6c): va dentro del orquestador. La dependencia nueva `cronsim` obliga a reconstruir las imágenes
  (`docker compose -f docker-compose.dev.yml up --build`).
- Orquestador (1.6a): servicio `orchestrator` del compose de desarrollo (`app worker orchestrator`); igual que el relay,
  pueden correr varios y solo uno trabaja. Sus logs llevan `worker=orchestrator`.
- Relay del outbox (1.5c): servicio `relay` del compose de desarrollo (`app worker relay`). Pueden correr varios
  (`--scale relay=2`): uno publica y los demás esperan. Sus logs llevan `worker=outbox_relay`.
- Tests de integración (se saltan si falta su variable):
  - cola y reencolado: `REDIS_INTEGRATION_URL=redis://localhost:6379/0 pytest -m integration`;
  - candado distribuido (1.4): `MYSQL_INTEGRATION_URL=mysql+pymysql://usuario:clave@host/base pytest -m integration`. El usuario debe poder
    hacer `KILL` de sus propias conexiones (lo hace cualquier usuario de MySQL).
  - bus de eventos (1.5b): `NATS_INTEGRATION_URL=nats://localhost:4222 pytest -m integration`. Crea los streams si faltan y
    borra al acabar sus consumidores y mensajes de prueba.
  - El contenedor `api` no trae `pytest`; con el stack de desarrollo, Redis, MySQL y NATS no se publican en el host, así que esos tests se
    han probado ejecutando el cuerpo del test dentro del contenedor.
- El `DATABASE_URL` de SQLite solo sirve para que `settings` cargue; los tests `db` crean su propia base en un fichero temporal.
- Las dependencias directas de `requirements/*.txt` están fijadas con `==` (paso 0.1, 2026-11-24). Las transitivas no; el fichero de bloqueo está en B-097.
- `httpx2` lo usa el `TestClient` de Starlette; `httpx` se mantiene como respaldo.

Estado verificado el 2026-11-16: 187 tests `unit or http` en verde con Python 3.12.

## Límites entre módulos

```bash
lint-imports            # comprueba .importlinter (instalado con requirements/dev.txt)
```

- Normas, excepciones y reglas de uso: `AGENTS.md` › Límites entre módulos.
- Para comprobar que una norma funciona, añade un import prohibido de prueba, comprueba que `lint-imports` falla y deshazlo.
- La caché `.import_linter_cache/` está en `.gitignore`.

## Migraciones

```bash
docker compose -f docker-compose.dev.yml exec api alembic revision --autogenerate -m "describe change"
docker compose -f docker-compose.dev.yml exec api alembic upgrade head
docker compose -f docker-compose.dev.yml exec api alembic history
```

- `migrations/env.py` toma la URL de `config.settings` (el `sqlalchemy.url` de `alembic.ini` es un placeholder).
- Un módulo con modelos nuevos se añade a `app/bootstrap/models.py` (lo importa `migrations/env.py`); si falta, `tests/db/test_model_registry.py` falla. `alembic check` dice si los modelos y la base coinciden.
- La API aplica `upgrade head` en cada arranque Docker.

## Backoffice

Lo sirve la API (Mateu) en `/backoffice`; no tiene build propio. Pantallas en `app/modules/<módulo>/entrypoints/backoffice.py`,
menú en `app/bootstrap/backoffice/shell.py`. Ver `.agents/backoffice.md`.

## Ramas y remoto

- `main`: estable. `develop`: integración y rama de trabajo por defecto.
- El remoto `origin` es el repositorio GitLab del proyecto (antes GitHub).
- CI/CD: la gestiona el equipo de devops con Jenkins. El backend solo mantiene en el repo los comandos que debe ejecutar
  (tests `unit or http or db` y `lint-imports`; el marcador `db` se añadió en el paso 0.7 y hay que avisar a devops). El workflow antiguo de GitHub Actions se ha eliminado.

## Versionado

- `APP_VERSION` (constante en `config/settings.py`, ya no se lee del `.env`) se expone en `/version`.
- `CHANGELOG.md` solo documenta hasta 1.1.0.
