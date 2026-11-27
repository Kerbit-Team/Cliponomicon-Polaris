# Cliponomicon Polaris API

Backend de Cliponomicon Polaris construido con FastAPI, SQLAlchemy, Alembic, MySQL, Redis y RQ. El proyecto esta organizado por modulos de negocio para mantener separadas las rutas HTTP, los casos de uso, el dominio y la infraestructura.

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
- Backoffice con Mateu (`mateu-ui`), servido por la propia API en `/backoffice`.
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
- Backoffice: `http://localhost:8000/backoffice/`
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
- `redis`: cola RQ interna, sin puerto publicado en produccion.
- `mysql`: base de datos con volumen persistente.
- `video_storage`: volumen persistente para videos.

`docker-compose-reverse-proxy.yml` define produccion con reverse proxy en un unico fichero:

- `api`: ejecuta migraciones, seed de super admin y arranca Uvicorn.
- `worker`: ejecuta `python -m app.workers.video_processing`.
- `redis`: cola RQ interna.
- `mysql`: base de datos con volumen persistente.
- `nginx`: reverse proxy publico con HTTPS para la API (y con ella el backoffice, en `/backoffice`).
- `nginx-bootstrap`: Nginx temporal HTTP para emitir certificados iniciales.
- `certbot`: emision y renovacion de certificados Let's Encrypt.

`docker-compose.dev.yml` define desarrollo:

- Monta el codigo local en `/app`.
- Arranca Uvicorn con `--reload`.
- Publica la API solo en `127.0.0.1`.
- Mantiene MySQL y Redis internos a la red Docker.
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
https://api.tudominio.com              -> nginx -> api:8000
https://api.tudominio.com/backoffice/  -> nginx -> api:8000 (backoffice Mateu)
```

Antes de levantarlo en produccion:

1. Crea un registro DNS `A` para `API_DOMAIN` apuntando a la IP publica del servidor.
2. Abre los puertos `80` y `443` en firewall/proveedor.
3. Configura `.env` o `stack.env` con tus dominios reales:

```env
API_DOMAIN=api.tudominio.com
LETSENCRYPT_EMAIL=admin@tudominio.com
APP_ROOT_PATH=
NGINX_HTTP_PORT=80
NGINX_HTTPS_PORT=443
NGINX_CLIENT_MAX_BODY_SIZE=600m
```

Para emitir certificados por primera vez, levanta el Nginx temporal de bootstrap. Solo sirve HTTP y la carpeta de challenges de Let's Encrypt:

```bash
docker compose -f docker-compose-reverse-proxy.yml --profile bootstrap up -d nginx-bootstrap
```

Despues emite el certificado del dominio:

```bash
docker compose -f docker-compose-reverse-proxy.yml run --rm certbot certonly \
  --webroot \
  -w /var/www/certbot \
  -d api.tudominio.com \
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

Con el fichero de reverse proxy, Nginx publica `80` y `443`. La API mantiene su puerto directo ligado a `127.0.0.1`; MySQL y Redis quedan internos a la red Docker.

## Variables de Entorno

El proyecto lee `.env` en local y tambien `stack.env` si existe en Docker/Portainer.

En el `.env` solo va lo necesario para arrancar, conectar y desplegar. Lo que se ajusta en el día a día
(sesiones, OIDC, CORS, límites de subida, procesado, Discord, claves de Steam…) se cambia en el backoffice:
ver [Configuración desde el backoffice](#configuración-desde-el-backoffice).

Variables principales:

| Variable | Uso |
| --- | --- |
| `APP_ROOT_PATH` | Prefijo publico si la API se sirve bajo una subruta, por ejemplo `/api`. Vacio por defecto. |
| `APP_ENV` | Entorno logico. `local`, `dev` o `development` activan logging DEBUG. |
| `LOG_FORMAT` | `pretty` para desarrollo legible o `json` para logs estructurados. |
| `LOG_LEVEL` | Nivel opcional: `DEBUG`, `INFO`, `WARNING`, `ERROR` o `CRITICAL`. |
| `APP_HOST` | Host esperado para arranque local si se usa externamente. |
| `APP_PORT` | Puerto local publicado por Docker para la API. |
| `API_DOMAIN` | Dominio publico HTTPS de la API cuando se usa Nginx. |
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
| `ENCRYPTION_KEY` | Llave que cifra los ajustes secretos guardados desde el backoffice. Se crea con `app generate-key`. Ver [Configuración desde el backoffice](#configuración-desde-el-backoffice). |
| `VIDEO_STORAGE_PATH` | Carpeta/volumen donde se guardan originales, variantes y miniaturas. |
| `MAX_BULK_VIDEO_UPLOADS` | Numero maximo de videos en subida bulk. Por defecto `5`. |
| `REDIS_URL` | URL de Redis usada por API y worker. |
| `NATS_URL` | URL de NATS JetStream (bus de eventos y cola de trabajos). Por defecto `nats://nats:4222`. |

Ejemplo minimo:

```env
APP_ROOT_PATH=
APP_ENV=local
LOG_FORMAT=pretty
LOG_LEVEL=
APP_PORT=8000

API_DOMAIN=api.example.com
LETSENCRYPT_EMAIL=admin@example.com
NGINX_HTTP_PORT=80
NGINX_HTTPS_PORT=443
NGINX_CLIENT_MAX_BODY_SIZE=600m

MYSQL_DATABASE=polaris
MYSQL_USER=polaris
MYSQL_PASSWORD=polaris_password
MYSQL_ROOT_PASSWORD=root_password
DATABASE_URL=mysql+pymysql://polaris:polaris_password@mysql:3306/polaris

SECRET_KEY=change-me-in-real-env
ENCRYPTION_KEY=change-me-in-real-env

VIDEO_STORAGE_PATH=/app/storage/videos

REDIS_URL=redis://redis:6379/0
NATS_URL=nats://nats:4222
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
| `app generate-key` | Imprime una llave aleatoria para `SECRET_KEY` o `ENCRYPTION_KEY`. |
| `app create-superuser` | Crea el primer `super_admin` de la instancia. |
| `app reset-password <usuario>` | Pone una contraseña nueva a un usuario local. |
| `app worker` | El rol worker completo (supervisor): relay del outbox y orquestador en hilos, y procesos que ejecutan los trabajos. Se queda en marcha hasta SIGTERM o Ctrl+C; al parar, espera a los trabajos en curso. |
| `app worker jobs` | Ejecuta las órdenes de los flujos (p. ej., borrar los ficheros de un clip borrado). Se queda en marcha hasta SIGTERM o Ctrl+C; pueden correr varios y se reparten el trabajo. |
| `app worker orchestrator` | Ejecuta los flujos: escucha los eventos y manda las órdenes. Se queda en marcha hasta SIGTERM o Ctrl+C; si hay varios, solo uno trabaja. |
| `app worker relay` | Publica en NATS los eventos pendientes del outbox. Se queda en marcha hasta SIGTERM o Ctrl+C; si hay varios, solo uno publica. |

Todas terminan con código 0 si van bien y 1 si hay un error (el mensaje sale por la salida de errores).

### `app generate-key`

Imprime 32 bytes aleatorios en base64 (apto para URL). No guarda nada ni necesita `.env`,
así que sirve antes de configurar la instancia:

```bash
docker compose run --rm --no-deps api app generate-key
```

Copiar el valor en `SECRET_KEY` del `.env`. Cambiar `SECRET_KEY` invalida todos los tokens emitidos.
Ejecutarlo otra vez para `ENCRYPTION_KEY`: deben ser llaves distintas.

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

## Backoffice (Mateu)

El backoffice lo sirve la propia API, hecho con [Mateu](https://github.com/miguelperezcolom/mateu):

- URL: `http://localhost:8000/backoffice/` (en producción, `https://<API_DOMAIN>/backoffice/`).
- Entran solo `admin` y `super_admin`, con su usuario y contraseña locales. El primero se crea con `app create-superuser`.
- La sesión dura 15 minutos (lo que dura el token de acceso); después pide entrar otra vez. Salir: `/backoffice/logout`.
- Pantallas:
  - «Estado»: versión, si hay super admin y número de usuarios;
  - «Configuración» (solo `super_admin`): un formulario por sección, con su historial. Ver abajo.
- El backoffice viejo (React, en `backoffice/`) se retiró el 2026-11-25. Usuarios, vídeos, cola y auditoría se hacen por ahora
  con la API (`/docs`, rutas `/users` y `/admin`) o el comando `app`, hasta que tengan su pantalla en Mateu.

La imagen Docker ya trae la página (el renderizador `mateu-vaadin`, indicado en `MATEU_UI`). Fuera de Docker hay que
descargarlo una vez y decir dónde está; sin `MATEU_UI` solo responde la API de Mateu, sin página:

```bash
curl -fLo /tmp/mateu-vaadin.jar https://repo1.maven.org/maven2/io/mateu/mateu-vaadin/3.0.6/mateu-vaadin-3.0.6.jar
echo "78e68798e5c4ccd1d00be3c210ca3b696c9bf5faaa42998e0e2dcf18d8cf23d6  /tmp/mateu-vaadin.jar" | sha256sum -c
MATEU_UI=/tmp/mateu-vaadin.jar uvicorn run:app --reload
```

La versión del jar debe ser la misma que la de `mateu-ui` en `requirements/base.txt`.

## Configuración desde el backoffice

Los ajustes de funcionamiento se cambian en el backoffice, menú «Configuración», y no en el `.env`.
Solo puede verlos y cambiarlos un `super_admin`.

- Cada sección es un formulario. Cada campo muestra su explicación y sus límites; un valor fuera de límites se rechaza
  con un mensaje y no se guarda nada.
- Se guarda solo lo que cambia respecto al valor por defecto, con quién y cuándo. Volver a poner el valor por defecto
  borra el ajuste guardado.
- Los cambios se aplican sin reiniciar: en el proceso que guarda, al momento; en los demás procesos, en menos de 60 segundos.
- «Historial» lista los últimos cambios. Elegir una fila y pulsar «Restaurar» pone el valor que había antes de ese cambio
  (la restauración también queda en el historial).
- Los ajustes secretos (claves, contraseñas) se guardan cifrados con `ENCRYPTION_KEY`. En el formulario siempre salen vacíos,
  con un campo que dice si están configurados; para cambiarlos se escribe el valor nuevo, y si se deja vacío no cambian.
  Nunca salen en los logs.
- **Guardar `ENCRYPTION_KEY` junto a los backups.** Si se pierde o se cambia, los secretos guardados no se pueden leer:
  la aplicación usa su valor por defecto y avisa en los logs, y hay que volver a escribirlos en el backoffice.

Ajustes disponibles:

🔒 = secreto (cifrado, nunca se muestra).

| Sección | Ajuste | Por defecto | Antes en el `.env` |
| --- | --- | --- | --- |
| Sesión | Duración del token de acceso, minutos (1–1440). También es lo que dura la sesión del backoffice | 15 | `ACCESS_TOKEN_EXPIRE_MINUTES` |
| Sesión | Duración del token de refresco, días (1–365) | 7 | `REFRESH_TOKEN_EXPIRE_DAYS` |
| Inicio de sesión OIDC | Activado | no | `OIDC_ENABLED` |
| Inicio de sesión OIDC | Issuer; endpoints de autorización y token; JWKS (vacíos: se deducen del issuer) | vacío | `OIDC_ISSUER_URL`, `OIDC_AUTHORIZATION_ENDPOINT`, `OIDC_TOKEN_ENDPOINT`, `OIDC_JWKS_URI` |
| Inicio de sesión OIDC | Client ID; client secret 🔒 | vacío | `OIDC_CLIENT_ID`, `OIDC_CLIENT_SECRET` |
| Inicio de sesión OIDC | Scopes | `openid profile email` | `OIDC_SCOPE` |
| Inicio de sesión OIDC | Redirect URI (callback público de la API) | vacío | `OIDC_REDIRECT_URI` |
| Inicio de sesión OIDC | Dominios del frontend, uno por línea (vacío: los orígenes de CORS) | vacío | `OIDC_ALLOWED_FRONTEND_DOMAINS` |
| Inicio de sesión OIDC | Ruta de callback del frontend | `/login/oidc/callback` | `OIDC_FRONTEND_CALLBACK_PATH` |
| Inicio de sesión OIDC | Rol de las cuentas nuevas: `user` o `admin` (nunca `super_admin`) | `user` | `OIDC_DEFAULT_ROLE` |
| Inicio de sesión OIDC | Grupo de admins | vacío | `OIDC_ADMIN_GROUP` |
| Acceso desde navegadores (CORS) | Orígenes permitidos, uno por línea, con `http://` o `https://` (vacío: sin CORS) | vacío | `CORS_ALLOWED_ORIGINS` |
| Vídeos | Máximo de etiquetas por vídeo (0–50) | 6 | `MAX_VIDEO_TAGS` |
| Subidas | Tamaño mínimo y máximo, en MB (vacío: sin límite en ese lado) | sin mínimo, máximo 500 | `MAX_VIDEO_SIZE_BYTES` (en bytes); el mínimo es nuevo |
| Subidas | Duración mínima y máxima, en segundos (vacío: sin límite en ese lado) | sin mínimo, máximo 300 | `MAX_VIDEO_DURATION_SECONDS`; el mínimo es nuevo |
| Subidas | Tipos de vídeo admitidos, uno por línea (`video/...`) | `video/mp4`, `video/webm` | `VIDEO_ALLOWED_MIME_TYPES` |
| Procesado | Reintentos si falla (0–10) | 3 | `VIDEO_PROCESSING_MAX_ATTEMPTS` |
| Procesado | Tiempo máximo por trabajo, segundos (60–14400) | 900 | `VIDEO_PROCESSING_JOB_TIMEOUT_SECONDS` |
| Interacciones | Máximo de reacciones por usuario (1–20) | 2 | `MAX_VIDEO_REACTIONS_PER_USER` |
| Aviso en Discord | Activado; webhook 🔒; URL pública de los clips | no; vacío; vacío | `DISCORD_WEBHOOK_ENABLED`, `DISCORD_WEBHOOK_URL`, `PUBLIC_CLIP_BASE_URL` |
| Mensajería | Revisión del outbox, segundos (1–60); días que se guardan los mensajes publicados y los ya procesados (0: nunca se borran); días de los eventos en NATS; tamaño máximo de eventos y de la cola de trabajos en NATS, MB; aviso de trabajo en marcha, segundos (5–600) | 5; 7 y 14; 7; 1024 y 1024; 30 | nuevo |
| Supervisor | Mínimo y máximo de procesos de trabajo (0: automático, núcleos − 1); minutos sin trabajo antes de quitar uno; tope de memoria, %; espera entre cambios, segundos; espera del apagado, minutos; prioridad de los procesos (nice); latido del supervisor, segundos; sin latido para darlo por caído, segundos; horas que se guardan los workers parados o caídos | 1 y 0; 2; 85; 15; 5; 10; 10; 30; 24 | nuevo |
| Orquestación | Reintentos de un paso que falla (0–10); esperas antes del 1.º, 2.º y 3.º reintento, minutos (el resto repite la última); tiempo sin respuesta de un paso, minutos; días que se guardan los flujos muertos y los terminados (0: nunca se borran); zona horaria de las tareas programadas (nombre IANA) | 3; 1, 5 y 15; 60; 30 y 30; UTC | nuevo |
| Steam y SteamGridDB | Clave de Steam 🔒; URL de Steam; clave de SteamGridDB 🔒; URL de SteamGridDB | vacío; URL oficial; vacío; URL oficial | `STEAM_WEB_API_KEY`, `STEAM_WEB_API_BASE_URL`, `STEAMGRIDDB_API_KEY`, `STEAMGRIDDB_API_BASE_URL` |

Notas:

- Si un mínimo es mayor que su máximo, no se guarda.
- Un cambio de duración de tokens afecta a los tokens nuevos; uno de tiempo máximo por trabajo, a los trabajos que entren
  en la cola después.
- El aviso de Discord ya no tiene respaldo: sin «URL pública de los clips» no se envía.
- Ya no son configurables: `APP_NAME`, `APP_VERSION`, `JWT_ALGORITHM` y `VIDEO_PROCESSING_QUEUE_NAME` (fijos en el código)
  y `APP_DEBUG` (no se usaba).

Las variables que pasan al backoffice desaparecen del `.env`: si siguen en un `.env` antiguo, se ignoran.
**Antes de actualizar, apuntar sus valores para volver a ponerlos en el backoffice.** Hasta entonces, la instancia usa los
valores por defecto: OIDC, Steam y Discord quedan sin configurar y CORS sin orígenes (un frontend en otro dominio no podrá
llamar a la API hasta que se añada su origen).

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

- `file`: `video/mp4` o `video/webm` por defecto; tipos, tamaño y duración se configuran en Configuración › Subidas.
- `title`: requerido, maximo 255.
- `description`: opcional, maximo 5000.
- `is_registered_only`: boolean.
- `category_ids`: lista de UUID.
- `tags`: lista de strings, máximo configurado en Configuración › Vídeos.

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

Necesitas MySQL, Redis, NATS (con JetStream) y FFmpeg accesibles desde tu maquina. Ajusta:

```env
DATABASE_URL=mysql+pymysql://...
REDIS_URL=redis://localhost:6379/0
NATS_URL=nats://localhost:4222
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

Test de integracion del candado distribuido (MySQL o MariaDB), opt-in:

```bash
set MYSQL_INTEGRATION_URL=mysql+pymysql://usuario:clave@localhost:3306/polaris
pytest -m integration tests/integration/test_mysql_distributed_lock.py
```

Test de integracion del bus de eventos (NATS JetStream), opt-in. Usa un NATS propio (`nats-test`, profile
`test` del compose de desarrollo), vacío en cada arranque y separado del consumidor `jobs` real (B-129):

```bash
docker compose -f docker-compose.dev.yml --profile test up -d nats-test
NATS_INTEGRATION_URL=nats://localhost:4223 ./run test -m integration tests/integration/test_nats_event_bus.py
```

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
