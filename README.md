# SpiderShare API

Backend de SpiderShare construido con FastAPI, SQLAlchemy, Alembic, MySQL, Redis y RQ. El proyecto esta organizado por modulos de negocio para mantener separadas las rutas HTTP, los casos de uso, el dominio y la infraestructura.

## Estado Actual

La API incluye:

- Autenticacion con JWT bearer.
- Gestion de usuarios, roles, passwords, perfil y avatares.
- Integracion publica con Steam para consultar juegos de perfiles publicos.
- Gestion de videos: subida, listado publico, detalle, descarga, streaming, miniaturas, favoritos y reacciones.
- Procesado asincrono de videos con Redis + RQ y worker separado.
- Estados de procesado: `pending`, `processing`, `ready`, `failed`.
- Historial de errores de procesado en `video_processing_errors`.
- Reintento de procesado para super admin.
- Idempotencia en `POST /videos` mediante `Idempotency-Key`.
- Logging con contexto de request, usuario, worker, job y video.
- Worker de videos `jaimito_worker` con logs tecnicos y mensajes marcados estilo Jaimito.
- Migraciones Alembic ejecutadas en el arranque Docker.
- Seed automatico de super admin.
- Tests unitarios y HTTP con dependencias fake.

## Stack

- Python 3.12 en Docker.
- FastAPI + Uvicorn.
- Pydantic Settings.
- SQLAlchemy + Alembic.
- MySQL 8.4.
- Redis 7 + RQ.
- FFmpeg para transcodificacion y miniaturas.
- python-jose para JWT.
- bcrypt para passwords.
- Backoffice React + Vite + TypeScript en `backoffice/`.
- Pytest + HTTPX para tests.

## Arquitectura

```text
app/
  bootstrap/
    app_factory.py          Crea FastAPI, middleware de logging y routers.
    cli.py                  Comando de consola `app` (ver Comando app).
  modules/
    auth/
      application/          Login, registro y password hashing.
      entrypoints/          Rutas y schemas HTTP.
      infrastructure/       JWT.
      wiring.py             Dependencias FastAPI del modulo.
    users/
      domain/               Entidad User, roles y reglas de permisos.
      entrypoints/          Rutas y schemas HTTP.
      infrastructure/       SQLAlchemy, mappers y repositorio.
      wiring.py
    steam/
      application/          Persistencia/upsert de juegos Steam.
      domain/               Entidad SteamGame y puertos.
      entrypoints/          Ruta publica de juegos.
      infrastructure/       Cliente/repositorio/modelos/mappers.
      wiring.py
    videos/
      application/          Upload, list, get, update, delete, favorite, react, process.
      domain/               Video, estados, permisos y puertos.
      entrypoints/          Rutas, schemas, validacion e idempotencia HTTP.
      infrastructure/       Modelos, mappers, repositorio y cola RQ.
      wiring.py
  shared/
    infrastructure/
      db/                   Base SQLAlchemy y sesiones.
      providers/
        steam/              Cliente Steam Web API.
        storage/            VideoStorage y VideoTranscoder.
      idempotency.py        Tabla y repositorio de idempotencia.
      logging.py            Logging con contextvars.
      jaimito_logging.py    Mensajes del worker Jaimito.
  workers/
    video_processing.py     Worker RQ de procesado de videos.
backoffice/                  Frontend administrativo React/Vite.
config/
  settings.py               Variables de entorno.
migrations/
  versions/                 Migraciones Alembic.
requirements/
tests/
storage/videos/
```

Cada modulo sigue esta idea:

- `domain`: entidades, enums, reglas puras y puertos.
- `application`: casos de uso.
- `entrypoints`: HTTP, schemas, validacion y traduccion de errores.
- `infrastructure`: adaptadores concretos, SQLAlchemy, mappers y servicios externos.
- `wiring.py`: dependencias de FastAPI.

## Arranque Rapido con Docker

Para desarrollo:

```bash
cp .env.example .env
# Poner en SECRET_KEY una llave nueva (ver «Comando app»)
docker compose -f docker-compose.dev.yml up --build
# La primera vez, crear el super admin (pide usuario y contraseña)
docker compose -f docker-compose.dev.yml exec api app create-superuser
```

Servicios en desarrollo:

- API: `http://localhost:8000`
- Backoffice: `http://localhost:5173`
- Docs OpenAPI: `http://localhost:8000/docs`
- MySQL: interno en la red Docker.
- Redis: interno en la red Docker.
- Worker: sin puerto, consume jobs desde Redis.

Healthcheck:

```bash
curl http://localhost:8000/health
```

Version:

```bash
curl http://localhost:8000/version
```

## Docker y Servicios

`docker-compose.yml` define produccion sin reverse proxy:

- `api`: ejecuta migraciones, seed de super admin y arranca Uvicorn.
- `worker`: ejecuta `python -m app.workers.video_processing`.
- `backoffice`: sirve el panel administrativo React ya compilado.
- `redis`: cola RQ interna, sin puerto publicado en produccion.
- `mysql`: base de datos con volumen persistente.
- `video_storage`: volumen persistente para videos.

`docker-compose-reverse-proxy.yml` define produccion con reverse proxy en un unico fichero:

- `api`: ejecuta migraciones, seed de super admin y arranca Uvicorn.
- `worker`: ejecuta `python -m app.workers.video_processing`.
- `backoffice`: sirve el panel administrativo React ya compilado usando `BACKOFFICE_PROXY_API_BASE_URL`, por defecto `/api`.
- `redis`: cola RQ interna.
- `mysql`: base de datos con volumen persistente.
- `nginx`: reverse proxy publico con HTTPS para API y backoffice.
- `nginx-bootstrap`: Nginx temporal HTTP para emitir certificados iniciales.
- `certbot`: emision y renovacion de certificados Let's Encrypt.

`docker-compose.dev.yml` define desarrollo:

- Monta el codigo local en `/app`.
- Arranca Uvicorn con `--reload`.
- Publica API y backoffice solo en `127.0.0.1`.
- Mantiene MySQL y Redis internos a la red Docker.
- Levanta el backoffice con Vite y hot reload.
- Monta `./storage/videos`.

Comandos utiles:

```bash
docker compose -f docker-compose.dev.yml logs -f api
docker compose -f docker-compose.dev.yml logs -f worker
docker compose -f docker-compose.dev.yml exec api sh
docker compose -f docker-compose.dev.yml down
```

Produccion:

```bash
docker compose up --build -d
```

Produccion con reverse proxy:

```bash
docker compose -f docker-compose-reverse-proxy.yml up --build -d
```

## Reverse Proxy HTTPS con Nginx

El reverse proxy vive en `docker-compose-reverse-proxy.yml`. Ese fichero incluye todos los servicios necesarios y su configuracion de Nginx vive en `deploy/nginx/nginx.conf`.

La topologia queda asi:

```text
https://api.tudominio.com       -> nginx -> api:8000
https://admin.tudominio.com     -> nginx -> backoffice:5173
https://admin.tudominio.com/api -> nginx -> api:8000
```

Antes de levantarlo en produccion:

1. Crea registros DNS `A` para `API_DOMAIN` y `BACKOFFICE_DOMAIN` apuntando a la IP publica del servidor.
2. Abre los puertos `80` y `443` en firewall/proveedor.
3. Configura `.env` o `stack.env` con tus dominios reales:

```env
API_DOMAIN=api.tudominio.com
BACKOFFICE_DOMAIN=admin.tudominio.com
LETSENCRYPT_EMAIL=admin@tudominio.com
APP_ROOT_PATH=/api
BACKOFFICE_PROXY_API_BASE_URL=/api
NGINX_HTTP_PORT=80
NGINX_HTTPS_PORT=443
NGINX_CLIENT_MAX_BODY_SIZE=600m
```

Para emitir certificados por primera vez, levanta el Nginx temporal de bootstrap. Solo sirve HTTP y la carpeta de challenges de Let's Encrypt:

```bash
docker compose -f docker-compose-reverse-proxy.yml --profile bootstrap up -d nginx-bootstrap
```

Despues emite un certificado para cada dominio:

```bash
docker compose -f docker-compose-reverse-proxy.yml run --rm certbot certonly \
  --webroot \
  -w /var/www/certbot \
  -d api.tudominio.com \
  --email admin@tudominio.com \
  --agree-tos \
  --no-eff-email

docker compose -f docker-compose-reverse-proxy.yml run --rm certbot certonly \
  --webroot \
  -w /var/www/certbot \
  -d admin.tudominio.com \
  --email admin@tudominio.com \
  --agree-tos \
  --no-eff-email
```

Para cambiar del bootstrap al proxy HTTPS real:

```bash
docker compose -f docker-compose-reverse-proxy.yml --profile bootstrap stop nginx-bootstrap
docker compose -f docker-compose-reverse-proxy.yml up --build -d
```

Renovacion con el servicio incluido:

```bash
docker compose -f docker-compose-reverse-proxy.yml run --rm certbot renew --webroot -w /var/www/certbot
docker compose -f docker-compose-reverse-proxy.yml exec nginx nginx -s reload
```

Con el fichero de reverse proxy, Nginx publica `80` y `443`. API y backoffice mantienen sus puertos directos ligados a `127.0.0.1`; MySQL y Redis quedan internos a la red Docker.

## Variables de Entorno

El proyecto lee `.env` en local y tambien `stack.env` si existe en Docker/Portainer.

Variables principales:

| Variable | Uso |
| --- | --- |
| `APP_NAME` | Nombre de la aplicacion. |
| `APP_VERSION` | Version devuelta por `/version`. |
| `APP_ROOT_PATH` | Prefijo publico si la API se sirve bajo una subruta, por ejemplo `/api`. Vacio por defecto. |
| `APP_ENV` | Entorno logico. `local`, `dev` o `development` activan logging DEBUG. |
| `APP_DEBUG` | Flag de debug. |
| `LOG_FORMAT` | `pretty` para desarrollo legible o `json` para logs estructurados. |
| `LOG_LEVEL` | Nivel opcional: `DEBUG`, `INFO`, `WARNING`, `ERROR` o `CRITICAL`. |
| `APP_HOST` | Host esperado para arranque local si se usa externamente. |
| `APP_PORT` | Puerto local publicado por Docker para la API. |
| `BACKOFFICE_PORT` | Puerto local publicado por Docker para el backoffice. |
| `BACKOFFICE_API_BASE_URL` | URL base usada por el backoffice para llamar a la API. |
| `BACKOFFICE_PROXY_API_BASE_URL` | URL base del backoffice cuando se compila para Nginx. Por defecto `/api`. |
| `API_DOMAIN` | Dominio publico HTTPS de la API cuando se usa Nginx. |
| `BACKOFFICE_DOMAIN` | Dominio publico HTTPS del backoffice cuando se usa Nginx. |
| `LETSENCRYPT_EMAIL` | Email para emitir certificados Let's Encrypt. |
| `NGINX_HTTP_PORT` | Puerto HTTP publicado por Nginx en produccion. Por defecto `80`. |
| `NGINX_HTTPS_PORT` | Puerto HTTPS publicado por Nginx en produccion. Por defecto `443`. |
| `NGINX_CLIENT_MAX_BODY_SIZE` | Limite de subida aceptado por Nginx. |
| `DATABASE_URL` | URL SQLAlchemy usada por app y Alembic. |
| `MYSQL_HOST` | Host MySQL para compose/configuracion auxiliar. |
| `MYSQL_DATABASE` | Base de datos MySQL. |
| `MYSQL_USER` | Usuario MySQL. |
| `MYSQL_PASSWORD` | Password MySQL. |
| `MYSQL_ROOT_PASSWORD` | Password root MySQL. |
| `SECRET_KEY` | Clave para firmar JWT. Debe ser larga y secreta. |
| `JWT_ALGORITHM` | Algoritmo JWT. Por defecto `HS256`. |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | Minutos de vida del token. |
| `OIDC_ENABLED` | Activa login OIDC/SSO. |
| `OIDC_ISSUER_URL` | Issuer del realm/proveedor OIDC. |
| `OIDC_AUTHORIZATION_ENDPOINT` | Endpoint de autorizacion OIDC opcional; si se omite se deriva del issuer. |
| `OIDC_TOKEN_ENDPOINT` | Endpoint de token OIDC opcional; si se omite se deriva del issuer. |
| `OIDC_JWKS_URI` | JWKS OIDC opcional; si se omite se deriva del issuer. |
| `OIDC_CLIENT_ID` | Client ID registrado en el proveedor OIDC. |
| `OIDC_CLIENT_SECRET` | Client secret registrado en el proveedor OIDC. |
| `OIDC_SCOPE` | Scopes solicitados al proveedor OIDC. |
| `OIDC_REDIRECT_URI` | Callback publico de la API que debe registrarse en el proveedor OIDC, por ejemplo `https://api.example.com/auth/oidc/callback`. |
| `OIDC_ALLOWED_FRONTEND_DOMAINS` | Dominios frontend autorizados para la vuelta final tras OIDC, separados por comas. Si se omite, se usan los dominios de `CORS_ALLOWED_ORIGINS`. |
| `OIDC_FRONTEND_CALLBACK_PATH` | Ruta de callback que debe existir en cada frontend autorizado. Por defecto `/login/oidc/callback`. |
| `OIDC_DEFAULT_ROLE` | Rol asignado a usuarios creados desde OIDC. |
| `STEAM_WEB_API_KEY` | API key de Steam. Necesaria para consultar Steam real. |
| `STEAM_WEB_API_BASE_URL` | URL base de Steam Web API. |
| `STEAMGRIDDB_API_KEY` | Bearer token de SteamGridDB para buscar juegos e importar grids. |
| `STEAMGRIDDB_API_BASE_URL` | URL base de SteamGridDB API v2. |
| `VIDEO_STORAGE_PATH` | Carpeta/volumen donde se guardan originales, variantes y miniaturas. |
| `MAX_VIDEO_SIZE_BYTES` | Tamano maximo de subida. Por defecto `524288000` bytes. |
| `MAX_VIDEO_DURATION_SECONDS` | Duracion maxima aceptada. Por defecto `300`. |
| `MAX_BULK_VIDEO_UPLOADS` | Numero maximo de videos en subida bulk. Por defecto `5`. |
| `MAX_VIDEO_REACTIONS_PER_USER` | Numero maximo de reacciones distintas por usuario y video. |
| `VIDEO_ALLOWED_MIME_TYPES` | Lista JSON de MIME types permitidos. |
| `REDIS_URL` | URL de Redis usada por API y worker. |
| `VIDEO_PROCESSING_QUEUE_NAME` | Nombre de la cola RQ. |
| `VIDEO_PROCESSING_MAX_ATTEMPTS` | Reintentos maximos por job. |
| `VIDEO_PROCESSING_JOB_TIMEOUT_SECONDS` | Timeout maximo de cada job. |

Ejemplo minimo:

```env
APP_NAME=SpiderShare
APP_VERSION=1.0.0
APP_ROOT_PATH=
APP_ENV=local
APP_DEBUG=true
LOG_FORMAT=pretty
LOG_LEVEL=
APP_PORT=8000
BACKOFFICE_PORT=5173
BACKOFFICE_API_BASE_URL=http://localhost:8000
BACKOFFICE_PROXY_API_BASE_URL=/api

API_DOMAIN=api.example.com
BACKOFFICE_DOMAIN=admin.example.com
LETSENCRYPT_EMAIL=admin@example.com
NGINX_HTTP_PORT=80
NGINX_HTTPS_PORT=443
NGINX_CLIENT_MAX_BODY_SIZE=600m

MYSQL_DATABASE=spidershare
MYSQL_USER=spidershare
MYSQL_PASSWORD=spidershare_password
MYSQL_ROOT_PASSWORD=root_password
DATABASE_URL=mysql+pymysql://spidershare:spidershare_password@mysql:3306/spidershare

SECRET_KEY=change-me-in-real-env
JWT_ALGORITHM=HS256
ACCESS_TOKEN_EXPIRE_MINUTES=15

OIDC_ENABLED=false
OIDC_ISSUER_URL=https://keycloak.tudominio.com/realms/cliponomicon
OIDC_AUTHORIZATION_ENDPOINT=
OIDC_TOKEN_ENDPOINT=
OIDC_JWKS_URI=
OIDC_CLIENT_ID=cliponomicon
OIDC_CLIENT_SECRET=
OIDC_SCOPE=openid profile email
OIDC_REDIRECT_URI=https://api.example.com/auth/oidc/callback
OIDC_ALLOWED_FRONTEND_DOMAINS=admin.example.com,www.example.com
OIDC_FRONTEND_CALLBACK_PATH=/login/oidc/callback
OIDC_DEFAULT_ROLE=user

VIDEO_STORAGE_PATH=/app/storage/videos
MAX_VIDEO_SIZE_BYTES=524288000
MAX_VIDEO_DURATION_SECONDS=300
MAX_VIDEO_REACTIONS_PER_USER=2
VIDEO_ALLOWED_MIME_TYPES=["video/mp4","video/webm"]

REDIS_URL=redis://redis:6379/0
VIDEO_PROCESSING_QUEUE_NAME=video-processing
VIDEO_PROCESSING_MAX_ATTEMPTS=3
VIDEO_PROCESSING_JOB_TIMEOUT_SECONDS=900

STEAM_WEB_API_KEY=
STEAM_WEB_API_BASE_URL=https://api.steampowered.com
```

## Base de Datos y Migraciones

Alembic usa `DATABASE_URL` desde `config.settings`.

En Docker, la API ejecuta automaticamente:

```bash
alembic -c /app/alembic.ini upgrade head
```

Crear una migracion:

```bash
docker compose -f docker-compose.dev.yml exec api alembic revision --autogenerate -m "describe change"
```

Aplicar migraciones:

```bash
docker compose -f docker-compose.dev.yml exec api alembic upgrade head
```

Ver historial:

```bash
docker compose -f docker-compose.dev.yml exec api alembic history
```

Migraciones actuales importantes:

- `users`: tabla de usuarios y columna `role`.
- `steam_games`: cache/persistencia de juegos Steam.
- `videos`: videos, categorias, tags, favoritos y reacciones.
- `video_variants`: salidas de procesado y miniaturas.
- `video_processing_errors`: historial de fallos de procesado por intento.
- `idempotency_records`: soporte para `Idempotency-Key`.

## Comando app

La imagen trae el comando de consola `app` para administrar la instancia. Se ejecuta dentro del
contenedor `api` (con `docker-compose.yml`; en desarrollo, añadir `-f docker-compose.dev.yml`):

```bash
docker compose exec api app --help
```

Fuera de Docker es lo mismo con `python -m app ...` desde la raíz del repositorio.

| Orden | Para qué |
| --- | --- |
| `app generate-key` | Imprime una llave aleatoria para `SECRET_KEY` (y para `ENCRYPTION_KEY` cuando exista). |
| `app create-superuser` | Crea el primer `super_admin` de la instancia. |
| `app reset-password <usuario>` | Pone una contraseña nueva a un usuario local. |

Todas terminan con código 0 si van bien y 1 si hay un error (el mensaje sale por la salida de errores).

### `app generate-key`

Imprime 32 bytes aleatorios en base64 (apto para URL). No guarda nada ni necesita `.env`,
así que sirve antes de configurar la instancia:

```bash
docker compose run --rm --no-deps api app generate-key
```

Copiar el valor en `SECRET_KEY` del `.env`. Cambiar `SECRET_KEY` invalida todos los tokens emitidos.

### `app create-superuser`

Ya no hay super admin automático por variables de entorno: se crea a mano al poner en marcha la instancia.

```bash
docker compose exec api app create-superuser
```

- Pide el usuario y la contraseña dos veces, sin mostrarla. No guarda nada en ficheros.
- Usuario de 3 a 100 caracteres; contraseña de 8 a 128.
- Falla si ya existe un `super_admin` (usar `reset-password` para recuperar el acceso) o si el usuario ya existe.
- Para scripts: `--username` y `--password-stdin`, que lee la contraseña de la primera línea de la entrada estándar:

```bash
printf '%s\n' "$PASSWORD" | docker compose exec -T api app create-superuser --username admin --password-stdin
```

Si no hay ningún `super_admin`, la API arranca igualmente y en cada arranque escribe en los logs un aviso
con la orden que hay que ejecutar.

### `app reset-password <usuario>`

Para recuperar el acceso, por ejemplo si se olvida la contraseña del `super_admin`:

```bash
docker compose exec api app reset-password admin
```

- Pide la contraseña nueva dos veces, sin mostrarla. Mismos límites que arriba.
- Solo para cuentas locales: las de OIDC tienen la contraseña en el proveedor.
- Queda registrado en los logs (sin la contraseña).
- Admite `--password-stdin` igual que `create-superuser`.
- Los tokens ya emitidos siguen valiendo hasta que caducan (15 minutos el de acceso, 7 días el de
  refresco). La revocación llegará con las sesiones (B-067).

Requiere acceso a la máquina y a Docker, así que no da poderes nuevos a quien ya controla la instalación.

### Actualizar desde una versión con `SUPER_ADMIN_USERNAME`

El super admin que ya existe se conserva. `SUPER_ADMIN_USERNAME` y `SUPER_ADMIN_PASSWORD` ya no se usan:
se pueden borrar del `.env` (si siguen, se ignoran).

## Autenticacion y Roles

El login devuelve un JWT bearer token.

Roles:

- `user`
- `admin`
- `super_admin`

Reglas principales:

- `admin` puede crear usuarios `user`.
- `super_admin` puede crear `admin` y `user`.
- Nadie crea `super_admin` desde `/auth/register`.
- Un usuario puede gestionarse a si mismo, salvo cambiar su propio `role` o `is_active`.
- Un rol solo puede gestionar usuarios de rango inferior.
- Usuarios inactivos no pueden autenticarse.

Header:

```http
Authorization: Bearer <token>
```

## Endpoints

### General

| Metodo | Ruta | Auth | Descripcion |
| --- | --- | --- | --- |
| `GET` | `/health` | No | Estado basico. |
| `GET` | `/version` | No | Version configurada. |

### Auth

| Metodo | Ruta | Auth | Descripcion |
| --- | --- | --- | --- |
| `POST` | `/auth/login` | No | Login con JSON o form `username/password`. |
| `POST` | `/auth/register` | Admin | Crea un usuario permitido por rol. |
| `GET` | `/auth/me` | Si | Devuelve el usuario autenticado. |

### Users

| Metodo | Ruta | Auth | Descripcion |
| --- | --- | --- | --- |
| `GET` | `/users` | Admin | Lista usuarios visibles para el admin actual. |
| `GET` | `/users/{user_id}` | Si | Obtiene un usuario si hay permiso. |
| `PATCH` | `/users/{user_id}` | Si | Actualiza username, display name, bio, rol o estado. |
| `PATCH` | `/users/{user_id}/password` | Si | Cambia password. Para uno mismo exige password actual. |
| `PUT` | `/users/{user_id}/avatar` | Si | Sube avatar. Maximo 2 MB. |
| `GET` | `/users/{user_id}/avatar` | Si | Descarga avatar. |
| `DELETE` | `/users/{user_id}/avatar` | Si | Elimina avatar. |
| `DELETE` | `/users/{user_id}` | Si | Elimina usuario si hay permiso. No elimina super admin. |

### Steam

| Metodo | Ruta | Auth | Descripcion |
| --- | --- | --- | --- |
| `GET` | `/steam/users/{steam_id_or_vanity}/games` | No | Consulta juegos publicos de Steam y persiste juegos validos. |

Parametros:

- `include_played_free_games`: boolean, por defecto `true`.
- `language`: string, por defecto `english`.

`steam_id_or_vanity` acepta SteamID64, vanity name o URLs de Steam tipo `/id/...` y `/profiles/...`.

### Videos

| Metodo | Ruta | Auth | Descripcion |
| --- | --- | --- | --- |
| `POST` | `/videos` | Si | Sube original, crea video `pending`, encola procesado y responde `201`. |
| `GET` | `/category` | Publico | Lista categorias disponibles para videos. |
| `POST` | `/category` | Admin | Crea una categoria custom con thumbnails opcionales. |
| `GET` | `/category/steam/search` | Admin | Busca juegos en SteamGridDB para importar categoria. |
| `GET` | `/category/steam/games/{game_id}/grids` | Admin | Lista grids de SteamGridDB con paginado para seleccionar thumbnails. |
| `POST` | `/category/steam/import` | Admin | Importa/actualiza categoria desde SteamGridDB y guarda los grids elegidos o los primeros disponibles. |
| `PATCH` | `/category/{category_id}` | Admin | Edita una categoria. |
| `DELETE` | `/category/{category_id}` | Admin | Elimina una categoria y sus asociaciones con videos. |
| `POST` | `/videos/{video_id}/processing/retry` | Super admin | Limpia salidas de procesado y reencola un video no completo. |
| `GET` | `/videos` | Publico | Lista videos visibles. Acepta token opcional para incluir privados accesibles. |
| `GET` | `/videos/{video_id}` | Publico | Detalle si el video es visible para el usuario actual o anonimo. |
| `GET` | `/videos/{video_id}/download` | Publico | Descarga original si hay permiso. |
| `GET` | `/videos/{video_id}/stream` | Publico | Sirve variante procesada o el original. |
| `GET` | `/videos/{video_id}/thumbnail` | Publico | Sirve miniatura JPEG si hay permiso. |
| `PATCH` | `/videos/{video_id}` | Si | Actualiza metadata si owner/admin/super admin. |
| `DELETE` | `/videos/{video_id}` | Si | Elimina video si owner/super admin. |
| `POST` | `/interactions/videos/{video_id}/favorite` | Si | Marca favorito. |
| `DELETE` | `/interactions/videos/{video_id}/favorite` | Si | Quita favorito. |
| `GET` | `/interactions/me/video-favorites` | Si | Lista favoritos del usuario autenticado. |
| `GET` | `/interactions/videos/{video_id}/reactions` | Publico | Conteos de reacciones visibles. |
| `POST` | `/interactions/videos/{video_id}/reactions` | Si | Crea o actualiza reaccion. |
| `DELETE` | `/interactions/videos/{video_id}/reactions` | Si | Elimina reaccion del usuario. |

### Admin / Backoffice

| Metodo | Ruta | Auth | Descripcion |
| --- | --- | --- | --- |
| `GET` | `/admin/dashboard` | Admin | Resumen de videos, cola y servicios. |
| `GET` | `/admin/videos` | Admin | Lista administrativa de videos con filtros. |
| `GET` | `/admin/videos/{video_id}` | Admin | Detalle operativo de un video. |
| `POST` | `/admin/videos/{video_id}/processing/retry` | Super admin | Limpia salidas y reencola procesado de un video no completo. |
| `DELETE` | `/admin/videos/{video_id}` | Super admin | Borra un video desde backoffice. |
| `GET` | `/admin/worker/events` | Admin | Eventos estructurados derivados del procesado. |
| `GET` | `/admin/worker/logs` | Admin | Vista tipo consola generada desde `worker_events`. |
| `GET` | `/admin/queue/jobs` | Admin | Jobs visibles en RQ. |
| `GET` | `/admin/users` | Admin | Usuarios con conteo basico de videos. |
| `GET` | `/admin/audit` | Admin | Registro de auditoria administrativa. |

Filtros de `GET /videos`:

- `title`: busqueda parcial.
- `tags`: lista de tags.
- `category_ids`: lista de UUID.
- `owner_id`: UUID del propietario.
- `limit`: `1..100`, por defecto `20`.
- `offset`: por defecto `0`.

`GET /videos` es publico. Si no hay token, solo devuelve videos visibles para anonimos. Si hay token valido, puede incluir videos registrados/privados segun permisos.

Categorias:

- `source`: `custom` o `steam`.
- `steam_appid`: appid de Steam cuando la categoria representa un juego Steam.
- `steamgriddb_game_id`: id interno de SteamGridDB.
- `thumbnail_vertical_url`: grid vertical estable `600x900`.
- `thumbnail_horizontal_url`: grid horizontal estable `920x430`.

Importar desde SteamGridDB:

```bash
curl -X POST http://localhost:8000/category/steam/import \
  -H "Authorization: Bearer <admin-token>" \
  -H "Content-Type: application/json" \
  -d '{"steam_appid":400}'
```

Revisar grids antes de importar:

```bash
curl "http://localhost:8000/category/steam/games/22/grids?dimensions=600x900&limit=20&offset=0" \
  -H "Authorization: Bearer <admin-token>"
```

Importar con imagenes elegidas:

```bash
curl -X POST http://localhost:8000/category/steam/import \
  -H "Authorization: Bearer <admin-token>" \
  -H "Content-Type: application/json" \
  -d '{"steamgriddb_game_id":22,"thumbnail_vertical_url":"https://cdn.example.com/v.jpg","thumbnail_horizontal_url":"https://cdn.example.com/h.jpg"}'
```

Crear categoria custom:

```bash
curl -X POST http://localhost:8000/category \
  -H "Authorization: Bearer <admin-token>" \
  -H "Content-Type: application/json" \
  -d '{"name":"Indie","thumbnail_vertical_url":"https://example.com/v.jpg","thumbnail_horizontal_url":"https://example.com/h.jpg"}'
```

## Contrato de Videos

Las respuestas de video incluyen el propietario enriquecido:

```json
{
  "id": "video-uuid",
  "owner_id": "user-uuid",
  "owner": {
    "id": "user-uuid",
    "username": "alice",
    "display_name": "Alice"
  },
  "title": "Boss clip",
  "description": "Context",
  "processing_status": "pending",
  "playback_url": null,
  "download_url": "/videos/video-uuid/download"
}
```

Campos relevantes:

- `processing_status`: `pending`, `processing`, `ready`, `failed`.
- `playback_url`: aparece cuando el video esta `ready`.
- `download_url`: apunta al original.
- `thumbnail_url`: aparece cuando hay miniatura.
- `variants`: salidas procesadas por FFmpeg.
- `latest_processing_error`: ultimo fallo de procesado, si existe.
- `categories` y `tags`: metadata publica.
- `is_owner`, `can_edit`, `can_delete`, `is_favorite`, `reactions`: aparecen tanto en `GET /videos` como en `GET /videos/{video_id}`.

## Subida y Procesado de Videos

`POST /videos` recibe `multipart/form-data`:

- `file`: `video/mp4` o `video/webm` por defecto.
- `title`: requerido, maximo 255.
- `description`: opcional, maximo 5000.
- `is_registered_only`: boolean.
- `category_ids`: lista de UUID.
- `tags`: lista de strings, maximo configurado por `max_video_tags`.

Flujo:

1. La API valida usuario, metadata, MIME type, tamano y duracion.
2. Guarda el original en `VIDEO_STORAGE_PATH`.
3. Crea el video en base de datos con `processing_status=pending`.
4. Encola un job RQ con id `video-processing-{video_id}`.
5. Responde `201` sin esperar a FFmpeg.
6. El worker pasa el video a `processing`.
7. Si FFmpeg termina bien, guarda variantes/thumbnail y marca `ready`.
8. Si falla, marca `failed`, guarda una fila en `video_processing_errors` y deja logs con `video_id`, `job_id`, propietario, intento, duracion y error.

El worker debe compartir el mismo volumen de videos que la API.

Ver logs del worker:

```bash
docker compose -f docker-compose.dev.yml logs -f worker
```

Reejecutar worker manualmente dentro del stack:

```bash
docker compose -f docker-compose.dev.yml exec worker python -m app.workers.video_processing
```

Reintentar procesado como super admin:

```bash
curl -X POST http://localhost:8000/videos/<video_id>/processing/retry \
  -H "Authorization: Bearer <super-admin-token>"
```

El reintento solo acepta videos no completos (`pending`, `processing` o `failed`). Antes de reencolar, borra variantes, miniatura y temporales del video, conserva el original y deja el estado en `pending`.

## Idempotencia

`POST /videos` acepta:

```http
Idempotency-Key: <clave-unica-del-cliente>
```

Comportamiento:

- Misma key + mismo usuario + mismo payload: devuelve la misma respuesta guardada.
- Misma key + payload diferente: `409 Conflict`.
- Key en blanco: `400 Bad Request`.
- Request aun en proceso: `409 Conflict`.
- Error de servidor durante subida: se registra como failed para diagnostico.

La key se guarda por scope `videos.upload`, usuario y key. El payload se compara por hash de metadata y archivo.

## Logging

El logging se configura en `app/shared/infrastructure/logging.py`.

Cada linea incluye:

- `request_id`
- `client_ip`
- `auth_status`
- `user_id`
- `username`
- `user_role`
- `worker`
- `job_id`
- `video_id`
- `user_agent`

La API respeta `X-Request-ID` si llega y lo devuelve en la respuesta. Si no llega, genera uno nuevo.

Niveles:

- `INFO`: requests correctas, login/register correctos, subida, encolado, procesado terminado.
- `WARNING`: errores esperados de cliente, credenciales invalidas, conflictos de idempotencia.
- `ERROR`: respuestas `5xx`.
- `EXCEPTION`: fallos con traceback, como Redis caido, FFmpeg fallando o errores no controlados.

El worker usa `worker=jaimito_worker`, rellena `job_id` y `video_id`, registra `owner_id`, `username`, estado anterior/nuevo, duracion de transcodificacion y error, y ademas emite eventos:

- `event=jaimito.worker.waking_up`
- `event=jaimito.worker.redis_ready`
- `event=jaimito.worker.waiting`
- `event=jaimito.job.started`
- `event=jaimito.job.finished`
- `event=jaimito.job.failed`
- `event=jaimito.worker.shutting_down`

Ademas, el worker persiste eventos operativos en `worker_events` para que el backoffice pueda mostrar timeline y logs:

- arranque y apagado del worker
- Redis listo
- job recibido
- procesado completado
- procesado fallido
- reintentos solicitados desde backoffice

Las acciones sensibles del backoffice se registran en `admin_audit_entries`, incluyendo actor, accion, entidad afectada, resultado, metadata y fecha.

## Desarrollo Local sin Docker

```bash
python -m venv .venv
.venv\Scripts\activate
python -m pip install -r requirements/dev.txt
cp .env.example .env
```

Necesitas MySQL, Redis y FFmpeg accesibles desde tu maquina. Ajusta:

```env
DATABASE_URL=mysql+pymysql://...
REDIS_URL=redis://localhost:6379/0
VIDEO_STORAGE_PATH=./storage/videos
```

Migraciones:

```bash
alembic upgrade head
```

API:

```bash
uvicorn run:app --host 0.0.0.0 --port 8000 --reload --no-access-log
```

Worker:

```bash
python -m app.workers.video_processing
```

## Tests

Instalar dependencias:

```bash
python -m pip install -r requirements/dev.txt
```

Ejecutar todo:

```bash
pytest
```

Suites:

```bash
pytest -m unit
pytest -m http
pytest -m db
pytest -m "unit or http or db"
```

Marcas:

- `unit`: tests puros sin DB, red ni `TestClient`.
- `http`: rutas FastAPI con overrides de dependencias.
- `db`: repositorios y transacciones contra un fichero SQLite temporal, sin red ni servicios.
- `integration`: reservado para Docker o servicios externos reales.

Los tests actuales usan fakes para repositorios, storage, transcoder, cola y cliente Steam cuando corresponde.

Test de integracion Redis opt-in:

```bash
set REDIS_INTEGRATION_URL=redis://localhost:6379/0
pytest -m integration tests/integration/test_video_processing_queue.py
```

Si `REDIS_INTEGRATION_URL` no esta configurada, el test se salta.

## CI/CD

El changelog menciona despliegue mediante workflow GitHub Actions y webhook de Portainer. Si se usa ese flujo, los secretos esperados son:

```text
PORTAINER_WEBHOOK_URL
PORTAINER_API_TOKEN
```

Antes de desplegar:

```bash
pytest -m "unit or http or db"
docker compose -f docker-compose.dev.yml up --build
```

## Permisos Resumidos

Videos:

- Anonimo: puede listar/ver/descargar/stream/thumbnail/reacciones de videos publicos.
- Usuario autenticado: puede ver videos publicos y videos registrados; puede subir, favorito y reaccionar.
- Owner: puede editar y borrar sus videos.
- Admin: puede editar videos segun reglas del dominio.
- Super admin: puede borrar videos.

Users:

- Admin ve y gestiona usuarios de rango inferior.
- Super admin ve y gestiona admins y usuarios.
- Un usuario puede gestionar su propio perfil, avatar y password, con restricciones sobre rol/estado.

Auth:

- Token invalido, usuario inexistente o usuario inactivo se tratan como credenciales no validas.

## Respuestas y Errores Habituales

- `400`: payload invalido, archivo vacio, MIME no permitido, `Idempotency-Key` en blanco.
- `401`: falta token o credenciales invalidas en rutas protegidas.
- `403`: usuario autenticado sin permiso.
- `404`: recurso no encontrado o no visible.
- `409`: conflicto de idempotencia, limite de reacciones o video no listo para variante procesada.
- `413`: video/avatar demasiado grande.
- `422`: validacion de FastAPI/Pydantic.
- `503`: cola de procesado no disponible al subir video.

Si `POST /videos` devuelve `503`, mira el log de la API con el mismo `request_id`; debe incluir `queue_backend`, `video_id`, `owner_id` y `error_type`.

## Checklist para Cambios

Cuando cambies modelos:

```bash
alembic revision --autogenerate -m "describe change"
alembic upgrade head
```

Cuando cambies variables:

- Actualiza `.env.example`.
- Actualiza `stack.env` en Portainer.
- Actualiza este README.

Cuando cambies videos/worker:

- Prueba `POST /videos`.
- Comprueba que responde `pending`.
- Mira logs de `worker`.
- Comprueba que pasa a `ready` o `failed`.
- Prueba `/stream`, `/thumbnail` y `/download`.

Cuando cambies contratos HTTP:

- Actualiza schemas.
- Actualiza tests HTTP.
- Actualiza este README.

## Pendiente Conocido

- Limpieza periodica de archivos huerfanos.
- Integracion con webhooks de Discord.
- Tests de integracion end-to-end con Redis/MySQL reales y worker ejecutando FFmpeg.
- Contador de visualizaciones.
- Asociacion opcional entre videos y juegos de Steam.
- Subida por chunks si los limites actuales de archivo/proxy se quedan cortos.
