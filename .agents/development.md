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
defecto en `config/settings.py`. Listas (`CORS_ALLOWED_ORIGINS`, `OIDC_ALLOWED_FRONTEND_DOMAINS`) van separadas
por comas; `VIDEO_ALLOWED_MIME_TYPES` en JSON.

`.env` y `stack.env` no se versionan. `.env.example` debe contener solo placeholders.

## Stack completo con Docker

```bash
docker compose -f docker-compose.dev.yml up --build
docker compose -f docker-compose.dev.yml logs -f api worker
docker compose -f docker-compose.dev.yml exec api sh
docker compose -f docker-compose.dev.yml down
```

- API: `http://localhost:8000` (OpenAPI en `/docs`). Backoffice: `http://localhost:5173`.
- El código está montado en `/app`; Uvicorn recarga con cambios en `app/` y `config/`.
- **El worker no recarga**: reiniciar `worker` tras cambiar código de procesado
  (`docker compose -f docker-compose.dev.yml restart worker`).
- En dev los puertos se publican en `0.0.0.0` (accesibles desde la red local).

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
- Test de integración de cola: `REDIS_INTEGRATION_URL=redis://localhost:6379/0 pytest -m integration`.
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
- Los modelos deben importarse en `migrations/env.py` para que el autogenerate los detecte.
- La API aplica `upgrade head` en cada arranque Docker.

## Backoffice

```bash
cd backoffice
npm install
VITE_API_BASE_URL=http://localhost:8000 npm run dev
npm run build    # tsc -b && vite build
npm run lint
```

`VITE_API_BASE_URL` se fija en build; en el compose con proxy es `/api`. La API debe incluir el origen
del backoffice en `CORS_ALLOWED_ORIGINS` cuando están en orígenes distintos.

## Ramas y remoto

- `main`: estable. `develop`: integración y rama de trabajo por defecto.
- El remoto `origin` es el repositorio GitLab del proyecto (antes GitHub).
- CI/CD: la gestiona el equipo de devops con Jenkins. El backend solo mantiene en el repo los comandos que debe ejecutar
  (tests `unit or http or db` y `lint-imports`; el marcador `db` se añadió en el paso 0.7 y hay que avisar a devops). El workflow antiguo de GitHub Actions se ha eliminado.

## Versionado

- `APP_VERSION` (por defecto `1.2.0` en `settings.py`) se expone en `/version`.
- `CHANGELOG.md` solo documenta hasta 1.1.0.
