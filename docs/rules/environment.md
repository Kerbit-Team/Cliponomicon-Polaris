# Entorno y comandos

Se lee antes de ejecutar cualquier comando, al empezar en un equipo o al tocar Docker, compose o
variables. Sale de `development.md` y de la antigua persona `devops`. La CI/CD (Jenkins) y el
despliegue son de devops: el backend deja en el repo los comandos y la configuración que necesitan.

## La regla

- **Todo se ejecuta con `./run`** (`./run help`). Tests, `lint-imports` y ruff van en `.venv`, que
  `./run` crea con Python 3.12 y reinstala solo cuando cambia `requirements/`. El stack, en Docker.
- **Ningún fichero del repo lleva una ruta absoluta, el nombre de un equipo, una IP interna ni un
  dominio privado.** Lo que es de una persona va en su `.env` o su `settings.env`, ignorados. En
  ejemplos y en `.env.example`, `example.com` y placeholders.
- **Si un comando falla porque falta algo en el equipo, se dice y se para.** No se instala nada
  en el equipo de nadie sin que lo pida.
- **No se despliega ni se actúa contra un servidor** sin que el usuario lo pida en ese momento.

## Comandos

| Comando | Hace |
|---|---|
| `./run install` | Crea `.venv`, instala `requirements/dev.txt` y activa los hooks de git ([merge-requests.md](merge-requests.md)) |
| `./run check` | Documentación, `lint-imports`, `ruff check` y `pytest -m "unit or http or db"`. **Es lo que tiene que pasar antes de una MR** |
| `./run test [args]` | pytest; sin argumentos, `unit or http or db`. `./run test tests/http -k upload` |
| `./run engines [motor]` | Los tests `db` y los de motor en MySQL, MariaDB y PostgreSQL reales, en contenedores temporales que se borran al acabar. Necesita Docker |
| `./run imports` · `./run lint` · `./run docs` | Cada parte del check por separado |
| `./run up` · `./run down` · `./run logs [servicio]` | Stack de desarrollo: API con recarga y backoffice, worker, MySQL, Redis, NATS |
| `./run shell` | Una terminal en el contenedor `api` |
| `./run app <args>` | Comando de administración (`generate-key`, `create-superuser`, `reset-password`, `worker`…) |
| `./run migrate` · `./run revision "<msg>"` | `alembic upgrade head` y `revision --autogenerate` en el contenedor |
| `./run mr create\|update\|show\|comments` | La MR de la rama actual ([merge-requests.md](merge-requests.md)) |

**La CI de devops debe ejecutar lo mismo que `./run check`**: tests `unit or http or db` y
`lint-imports`. El marcador `db` llegó en el paso 0.7 y está pendiente de confirmar con devops.

`tools/check_agents_md.sh` (`./run docs`) comprueba: topes de líneas, enlaces relativos rotos,
línea `**Estado:**` de los planes abiertos y ningún `CLAUDE.md`.

## El stack de desarrollo

- API en `http://localhost:8000` (OpenAPI en `/docs`); backoffice en `/backoffice/`.
- El código está montado en `/app`; Uvicorn recarga con cambios en `app/` y `config/`.
- **El worker no recarga**: tras cambiar código de procesado, `docker compose -f
  docker-compose.dev.yml restart worker`.
- En dev los puertos se publican en `0.0.0.0`, accesibles desde la red local.
- La API aplica `alembic upgrade head` en cada arranque.
- **Roles del worker**: `app worker` arranca el supervisor, que lanza relay del outbox,
  orquestador (con el scheduler) y ejecutores de trabajos (`jobs-<n>`). Sus logs llevan
  `worker=<rol>`. Relay y orquestador admiten varias copias: solo una trabaja.
- **Migraciones**: `migrations/env.py` toma la URL de `config.settings`; el `sqlalchemy.url` de
  `alembic.ini` es un placeholder. `alembic check` dice si modelos y base coinciden.

## Sin Docker

Con MySQL 8.4, Redis 7, NATS y FFmpeg/ffprobe en el equipo: `source .venv/bin/activate`,
`alembic upgrade head`, `uvicorn run:app --reload --no-access-log` y, en otra terminal,
`python -m app worker` (supervisor; procesa los vídeos desde el 1.8).
Ajustar `DATABASE_URL`, `REDIS_URL` y `VIDEO_STORAGE_PATH` en `.env`.

**Dependencias**: las directas de `requirements/*.txt` están fijadas con `==`; las transitivas no
(lock en B-097). `httpx2` lo usa el `TestClient` de Starlette.

## Docker y compose

Antes de cambiar `Dockerfile` o `docker-compose.dev.yml`:

- **API y worker comparten el mismo volumen de vídeos y la misma configuración.**
- **MySQL, Redis y NATS solo en la red interna**; no se publican puertos de más (`nats-test` solo
  en `127.0.0.1`).
- **`docker compose -f <fichero> config`** valida el fichero tras el cambio.
- **El repo solo tiene el compose de desarrollo**: los de producción los construye devops y se
  borraron (B-092, acordado 2026-11-27). Lo que su compose necesita saber de un cambio (un
  servicio, una variable, un volumen) va a [release-v2.md](../notes/release-v2.md).
- **Healthchecks y orden de arranque** correctos; versiones de imágenes fijadas.

## Variables y ficheros de cada persona

| Fichero | Para | En git |
|---|---|---|
| `.env` | Arranque y conexión del stack (`cp .env.example .env`) | No |
| `.env.example` | La lista de variables, con placeholders | Sí |
| `settings.env` | `GITLAB_URL` y `GITLAB_TOKEN` para `./run mr` | No |
| `.claude/settings.json` | Permisos compartidos del agente | Sí |
| `.claude/settings.local.json` | Permisos propios | No |

- **`ENCRYPTION_KEY`** solo hace falta para guardar ajustes secretos; sin ella, el resto funciona.
- **Una variable nueva** va a `config/settings.py`, `.env.example` (con un comentario) y
  `README.md`, en la misma MR. Un parámetro de funcionamiento no es una variable
  ([code.md](code.md)).
- **El `.env` local de cada persona no se reescribe**: se añaden las líneas nuevas al final, sin
  mostrar valores, aunque haya variables que ya no se usen.

## El token de GitLab

`settings.env` lleva `GITLAB_URL` (la raíz de la instancia, sin la ruta del proyecto) y
`GITLAB_TOKEN`. Se crea en GitLab, *Edit profile → Access tokens*, **con permisos detallados y solo
los que hacen falta**: sobre el proyecto, *Merge Request* en lectura y escritura.

- **El token no se imprime ni se pega en el chat**; solo lo usa `./run mr`.
- **Sin token todo sigue funcionando**: el agente da el cuerpo de la MR para pegarlo.
- **El push no usa este token**, sino la credencial de git del equipo, y lo pide una persona.

## Empezar en un equipo

1. Docker con el plugin de compose, y Python 3.12 (`python3.12` en el `PATH`).
2. Acceso a GitLab configurado en git (el agente no pide ni guarda credenciales).
3. `cp .env.example .env` y ajústalo.
4. `./run install` y `./run check`: los dos pasan antes de tocar nada.
5. Si el agente va a gestionar MR, crea tu `settings.env`.

## Versiones

`APP_VERSION` es una constante de `config/settings.py` y se expone en `/version`. Las versiones y
`CHANGELOG.md` los gestiona el usuario. `CHANGELOG.md` solo llega hasta la 1.1.0.
