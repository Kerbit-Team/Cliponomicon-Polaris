# Cliponomicon Polaris API

Backend de Cliponomicon Polaris construido con FastAPI, SQLAlchemy, Alembic, MySQL (o MariaDB o PostgreSQL) y NATS. El proyecto esta organizado por modulos de negocio para mantener separadas las rutas HTTP, los casos de uso, el dominio y la infraestructura.

## Estado Actual

La API incluye:

- Autenticacion con JWT bearer.
- Gestion de usuarios, roles, passwords, perfil y avatares.
- Integracion publica con Steam para consultar juegos de perfiles publicos.
- Gestion de videos: subida, listado publico, detalle, descarga, streaming, miniaturas, favoritos y reacciones.
- Procesado asíncrono de vídeos como flujo del orquestador, ejecutado por el rol worker (`app worker`).
- Estados de procesado: `pending`, `processing`, `ready`, `failed`.
- Historial de errores de procesado en `video_processing_errors`.
- Reintento de procesado para super admin.
- Idempotencia en `POST /videos` mediante `Idempotency-Key`.
- Logging con contexto de request, usuario, worker, job y video.
- Migraciones Alembic ejecutadas en el arranque Docker.
- Seed automatico de super admin.
- Tests unitarios y HTTP con dependencias fake.

## Stack

- Python 3.12 en Docker.
- FastAPI + Uvicorn.
- Pydantic Settings.
- SQLAlchemy + Alembic.
- MySQL 8.4, MariaDB 11.8 o PostgreSQL 17 (ver [Motores de base de datos](#motores-de-base-de-datos)).
- NATS JetStream (eventos y órdenes).
- Redis 7: caché de las decisiones de la ACL (decisión 27c). Si no está, la API decide con MySQL (decisión 26).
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
      infrastructure/       Modelos, mappers y repositorio.
      wiring.py
  shared/
    infrastructure/
      db/                   Base SQLAlchemy y sesiones.
      providers/
        steam/              Cliente Steam Web API.
        storage/            VideoStorage y VideoTranscoder.
      idempotency.py        Tabla y repositorio de idempotencia.
      logging.py            Logging con contextvars.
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
- Redis y NATS: internos en la red Docker.
- Worker (`supervisor`): sin puerto, consume las órdenes de NATS.

Healthcheck:

```bash
curl http://localhost:8000/health
```

Version:

```bash
curl http://localhost:8000/version
```

## Docker y Servicios

Este repositorio solo tiene el compose de desarrollo, `docker-compose.dev.yml`. Los de producción los
construye devops (B-092):

- `api`: aplica las migraciones y arranca Uvicorn con `--reload`, con el código montado en `/app`.
- `supervisor`: el rol worker (`app worker`): relay del outbox, orquestador y ejecutores de trabajos. Sin
  `container_name` ni puerto, así que se pueden levantar varios (`docker compose -f docker-compose.dev.yml up -d
  --scale supervisor=2 supervisor`): se reparten los trabajos, y el relay y el orquestador trabajan solo en uno.
- `mysql`, `redis` y `nats`: internos a la red Docker.
- `nats-test` (profile `test`): NATS vacío para los tests de integración.

Comandos utiles:

```bash
docker compose -f docker-compose.dev.yml logs -f api
docker compose -f docker-compose.dev.yml logs -f worker
docker compose -f docker-compose.dev.yml exec api sh
docker compose -f docker-compose.dev.yml down
```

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
| `APP_PORT` | Puerto local publicado por Docker para la API. |
| `DATABASE_URL` | URL SQLAlchemy usada por app y Alembic. |
| `MYSQL_HOST` | Host MySQL para compose/configuracion auxiliar. |
| `MYSQL_DATABASE` | Base de datos MySQL. |
| `MYSQL_USER` | Usuario MySQL. |
| `MYSQL_PASSWORD` | Password MySQL. |
| `MYSQL_ROOT_PASSWORD` | Password root MySQL. |
| `SECRET_KEY` | Clave para firmar JWT. Debe ser larga y secreta. |
| `ENCRYPTION_KEY` | Llave que cifra los ajustes secretos guardados desde el backoffice. Se crea con `app generate-key`. Ver [Configuración desde el backoffice](#configuración-desde-el-backoffice). |
| `VIDEO_STORAGE_PATH` | Carpeta/volumen donde se guardan originales, variantes y miniaturas. |
| `REDIS_URL` | URL de Redis: caché de las decisiones de la ACL. Si no responde, la API sigue con MySQL y lo anota en el log. |
| `NATS_URL` | URL de NATS JetStream (bus de eventos y cola de trabajos). Por defecto `nats://nats:4222`. |

Ejemplo minimo:

```env
APP_ROOT_PATH=
APP_ENV=local
LOG_FORMAT=pretty
LOG_LEVEL=
APP_PORT=8000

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

## Motores de base de datos

`DATABASE_URL` elige el motor:

| Motor | Versión probada | `DATABASE_URL` |
|---|---|---|
| MySQL | 8.4 | `mysql+pymysql://usuario:clave@host:3306/polaris` |
| MariaDB | 11.8 | `mariadb+pymysql://usuario:clave@host:3306/polaris` |
| PostgreSQL | 17 | `postgresql+psycopg://usuario:clave@host:5432/polaris` |

- Una contraseña con `@`, `:`, `/` o `%` va codificada en la URL: `%40`, `%3A`, `%2F` y `%25`.
- Con MariaDB la URL empieza por `mariadb`, no por `mysql`: de ahí salen el programa de copias y un ajuste de la conexión.
- En MySQL y MariaDB, la base se crea con `utf8mb4` y la colación por defecto del servidor, que ignora mayúsculas y acentos.
- En PostgreSQL, la base es `UTF8` y el usuario es su dueño (o tiene `CREATE` en ella y en el esquema `public`): la migración
  añade la extensión `unaccent` y una colación. Con PgBouncer, en modo sesión: el candado de los workers es de la conexión.
- Una copia de seguridad solo se restaura en el motor que la hizo. Pasar los datos de un motor a otro aún no se puede (B-081).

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
contenedor `api`:

```bash
docker compose -f docker-compose.dev.yml exec api app --help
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
| `app media resume-processing` | Vuelve a lanzar el procesado de los clips `pending` o `processing` que no tienen un flujo de procesado en marcha. Se ejecuta una vez al actualizar desde V1, o para un clip cuyo flujo murió a medias. |
| `app media measure-files` | Mide lo que ocupa en disco cada clip, para el backoffice. Se ejecuta una vez tras actualizar. |
| `app worker relay` | Publica en NATS los eventos pendientes del outbox. Se queda en marcha hasta SIGTERM o Ctrl+C; si hay varios, solo uno publica. |
| `app restore "<ruta>"` | Restaura una copia de seguridad por su ruta, en el contenedor del worker. Ver [`app restore`](#app-restore). |
| `app maintenance on\|off\|status` | Activa, quita o muestra el modo mantenimiento: la API responde 503 (salvo `/health` y `/version`) y los workers no cogen trabajos nuevos. |

Todas terminan con código 0 si van bien y 1 si hay un error (el mensaje sale por la salida de errores).

### `app restore`

Se ejecuta en el contenedor del worker, que es quien ve las carpetas de destino. La ruta es la que enseña «Copias de
seguridad»: un `.sql.gz` (copia de la base) o la carpeta de una copia de vídeos, que trae su propia base.

```bash
docker compose -f docker-compose.dev.yml exec supervisor app restore "/backups/polaris/videos/<cadena>/<copia>"
```

1. Comprueba los checksums de la copia (y de la cadena, en una de vídeos) sin tocar nada.
2. Dice qué se perderá y pide escribir el nombre de la instancia (ajuste «Nombre de la instancia»).
3. Activa el mantenimiento y espera a que terminen los trabajos en marcha; Ctrl+C cancela y lo quita.
4. Guarda una copia de la base actual en el destino «Para la base», si lo hay.
5. Carga la base, deja la carpeta de vídeos como en la copia, aplica las migraciones y vacía las colas de NATS.
6. Quita el mantenimiento. Si algo falla desde el paso 5, la instancia sigue en mantenimiento: se revisa el error y se
   repite, o se abre como está con `app maintenance off`.

El registro de copias y los destinos quedan como estaban antes de restaurar.

### `app generate-key`

Imprime 32 bytes aleatorios en base64 (apto para URL). No guarda nada ni necesita `.env`,
así que sirve antes de configurar la instancia:

```bash
docker compose -f docker-compose.dev.yml run --rm --no-deps api app generate-key
```

Copiar el valor en `SECRET_KEY` del `.env`. Cambiar `SECRET_KEY` invalida todos los tokens emitidos.
Ejecutarlo otra vez para `ENCRYPTION_KEY`: deben ser llaves distintas.

### `app create-superuser`

Ya no hay super admin automático por variables de entorno: se crea a mano al poner en marcha la instancia.

```bash
docker compose -f docker-compose.dev.yml exec api app create-superuser
```

- Pide el usuario y la contraseña dos veces, sin mostrarla. No guarda nada en ficheros.
- Usuario de 3 a 100 caracteres; contraseña de 8 a 128.
- Falla si ya existe un `super_admin` (usar `reset-password` para recuperar el acceso) o si el usuario ya existe.
- Para scripts: `--username` y `--password-stdin`, que lee la contraseña de la primera línea de la entrada estándar:

```bash
printf '%s\n' "$PASSWORD" | docker compose -f docker-compose.dev.yml exec -T api app create-superuser --username admin --password-stdin
```

Si no hay ningún `super_admin`, la API arranca igualmente y en cada arranque escribe en los logs un aviso
con la orden que hay que ejecutar.

### `app reset-password <usuario>`

Para recuperar el acceso, por ejemplo si se olvida la contraseña del `super_admin`:

```bash
docker compose -f docker-compose.dev.yml exec api app reset-password admin
```

- Pide la contraseña nueva dos veces, sin mostrarla. Mismos límites que arriba.
- Solo para cuentas locales: las de OIDC tienen la contraseña en el proveedor.
- Queda registrado en los logs (sin la contraseña).
- Admite `--password-stdin` igual que `create-superuser`.
- Cierra todas las sesiones del usuario: nadie puede renovar con la contraseña vieja. Un token de
  acceso ya emitido vale hasta que caduca (15 minutos por defecto).

Requiere acceso a la máquina y a Docker, así que no da poderes nuevos a quien ya controla la instalación.

### `app media resume-processing`

Tras actualizar desde V1, los clips que estaban en cola de RQ quedan en `pending` sin flujo, y
«Reprocesar» los rechaza (409). Con el rol worker en marcha:

```bash
docker compose -f docker-compose.dev.yml exec api app media resume-processing
```

- Escribe `media.processing.requested` para cada clip `pending` o `processing` sin un flujo
  `media.clip.processing` en marcha, y lista los clips.
- No toca los `ready` ni los `failed` (esos se reprocesan con «Reprocesar»).
- Se puede repetir: un clip que ya tiene un flujo en marcha no arranca otro.
- Sirve también para un clip que se quedó en `pending` o `processing` porque su flujo murió a medias.

### `app media measure-files`

El backoffice enseña cuánto ocupa cada clip y el total. Los clips nuevos se miden solos; los que ya existían
salen con «—» hasta ejecutar una vez:

```bash
docker compose -f docker-compose.dev.yml exec api app media measure-files
```

- Cuenta el original, las variantes y la miniatura de cada clip.
- Se puede ejecutar con la instancia en marcha y repetir.

### Actualizar desde una versión con `SUPER_ADMIN_USERNAME`

El super admin que ya existe se conserva. `SUPER_ADMIN_USERNAME` y `SUPER_ADMIN_PASSWORD` ya no se usan:
se pueden borrar del `.env` (si siguen, se ignoran).

## Backoffice (Mateu)

El backoffice lo sirve la propia API, hecho con [Mateu](https://github.com/miguelperezcolom/mateu):

- URL: `http://localhost:8000/backoffice/` (en producción, `/backoffice/` bajo el dominio de la API).
- Entran solo `admin` y `super_admin`, con su usuario y contraseña locales. El primero se crea con `app create-superuser`.
- Sin «Recuérdame», la sesión dura 12 horas; con él, 30 días desde el último uso (tope de 90). Se ajusta en
  Configuración › Sesión. Salir: `/backoffice/logout`.
- Pantallas:
  - «Estado»: versión, si hay super admin y número de usuarios;
  - «Configuración» (solo `super_admin`): un formulario por sección, con su historial. Ver abajo.
- El backoffice viejo (React, en `backoffice/`) se retiró el 2026-11-25, y su API `/admin/*` en el 1.10. Usuarios,
  sesiones, vídeos, flujos y auditoría tienen su pantalla en Mateu.

La imagen Docker ya trae la página (el renderizador `mateu-primer`, indicado en `MATEU_UI`). Fuera de Docker hay que
descargarlo una vez y decir dónde está; sin `MATEU_UI` solo responde la API de Mateu, sin página:

```bash
curl -fLo /tmp/mateu-primer.jar https://repo1.maven.org/maven2/io/mateu/mateu-primer/3.0.25/mateu-primer-3.0.25.jar
echo "f2dab4d23abbfcd3e5c344efc771712c107aaa1e08ec2dc975b081317a8f1979  /tmp/mateu-primer.jar" | sha256sum -c
MATEU_UI=/tmp/mateu-primer.jar uvicorn run:app --reload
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
| Sesión | Sesión sin «Recuérdame», horas desde el login (1–168) | 12 | — |
| Sesión | Sesión con «Recuérdame», días desde el último uso (1–365) | 30 | `REFRESH_TOKEN_EXPIRE_DAYS` (antes, 7 días sin distinción) |
| Sesión | Tope de una sesión, días desde el login (1–3650); no puede ser menor que las otras dos | 90 | — |
| Sesión | Margen al renovar, segundos (0–300): el token recién sustituido aún sirve una vez; 0, sin margen | 30 | — |
| Sesión | Conservar sesiones cerradas, días (0–3650): la purga diaria borra las cerradas o caducadas hace más; 0, nunca | 30 | — |
| Sesión | Entrega del refresh token: `cookie` (httpOnly, mismo dominio o subdominios) o `body` (dominios distintos) | `cookie` | — |
| Sesión | Dominio de la cookie; vacío, el de la API | vacío | — |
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
| Acceso | Duración por defecto y máxima de un enlace temporal, en días (1–365) | 7 y 30 | nuevo |
| Acceso | Días que se guardan los enlaces caducados o revocados (1–365) | 30 | nuevo |
| Subidas | Tamaño mínimo y máximo, en MB (vacío: sin límite en ese lado) | sin mínimo, máximo 500 | `MAX_VIDEO_SIZE_BYTES` (en bytes); el mínimo es nuevo |
| Subidas | Duración mínima y máxima, en segundos (vacío: sin límite en ese lado) | sin mínimo, máximo 300 | `MAX_VIDEO_DURATION_SECONDS`; el mínimo es nuevo |
| Subidas | Tipos de vídeo admitidos, uno por línea (`video/...`) | `video/mp4`, `video/webm` | `VIDEO_ALLOWED_MIME_TYPES` |
| Procesado | Tiempo máximo por trabajo, segundos (60–14400): límite de cada paso de FFmpeg; si se pasa, se reintenta. Los reintentos son los de «Orquestación» | 900 | `VIDEO_PROCESSING_JOB_TIMEOUT_SECONDS`; `VIDEO_PROCESSING_MAX_ATTEMPTS` deja de leerse (1.8a) |
| Miniaturas | Instante por defecto, segundos (0–3600): fotograma al procesar un clip y al restablecer su miniatura; si el clip es más corto, su último fotograma | 0 | nuevo; antes, el segundo 1 fijo (B-128) |
| Miniaturas | Tamaño máximo de una imagen subida como miniatura, MB (1–50) | 5 | nuevo |
| Interacciones | Máximo de reacciones por usuario (1–20) | 2 | `MAX_VIDEO_REACTIONS_PER_USER` |
| Interacciones | Longitud máxima de un comentario, en caracteres sin los espacios de los extremos (1–10000) | 2000 | nuevo |
| Aviso en Discord | Activado; webhook de clips nuevos 🔒; webhook del carrusel 🔒; URL pública de la API (base de los enlaces `/share`); página de un clip en el frontend, con `{id}` (vacía: `/share` no redirige) | no; vacío; vacío; vacío; vacío | `DISCORD_WEBHOOK_ENABLED`, `DISCORD_WEBHOOK_URL`, `PUBLIC_CLIP_BASE_URL`; el webhook del carrusel y la página del frontend son nuevos (B-079) |
| Mensajería | Revisión del outbox, segundos (1–60); días que se guardan los mensajes publicados y los ya procesados (0: nunca se borran); días de los eventos en NATS; tamaño máximo de eventos y de la cola de trabajos en NATS, MB; aviso de trabajo en marcha, segundos (5–600) | 5; 7 y 14; 7; 1024 y 1024; 30 | nuevo |
| Supervisor | Mínimo y máximo de procesos de trabajo (0: automático, núcleos − 1); minutos sin trabajo antes de quitar uno; tope de memoria, %; espera entre cambios, segundos; espera del apagado, minutos; prioridad de los procesos (nice); latido del supervisor, segundos; sin latido para darlo por caído, segundos; horas que se guardan los workers parados o caídos | 1 y 0; 2; 85; 15; 5; 10; 10; 30; 24 | nuevo |
| Orquestación | Reintentos de un paso que falla (0–10); esperas antes del 1.º, 2.º y 3.º reintento, minutos (el resto repite la última); tiempo sin respuesta de un paso, minutos; días que se guardan los flujos muertos y los terminados (0: nunca se borran); zona horaria de las tareas programadas (nombre IANA) | 3; 1, 5 y 15; 60; 30 y 30; Europe/Madrid (antes UTC, B-078) | nuevo |
| Copias de seguridad | Nombre de la instancia (minúsculas, números y guiones): carpeta de esta instancia en cada destino; copias de la base que se guardan (1–365); copias de vídeos por cadena, la completa y sus incrementales (1–52) | polaris; 14; 4 | nuevo |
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
| `POST` | `/auth/login` | No | Login con JSON o form `username/password/remember_me`. Abre una sesión. |
| `POST` | `/auth/refresh` | No | Renueva con el refresh token (cookie o cuerpo); el usado deja de valer. |
| `POST` | `/auth/logout` | No | Cierra la sesión del refresh token y borra la cookie. |
| `GET` | `/auth/sessions` | Si | Tus sesiones abiertas, marcando la actual. |
| `DELETE` | `/auth/sessions` | Si | Cierra tus sesiones (`?keep_current=true`: menos la actual), o una con `/auth/sessions/{id}`. |
| `POST` | `/auth/register` | Admin | Crea un usuario permitido por rol. |
| `GET` | `/auth/me` | Si | Devuelve el usuario autenticado. |

### Users

| Metodo | Ruta | Auth | Descripcion |
| --- | --- | --- | --- |
| `GET` | `/users` | Admin | Lista usuarios visibles para el admin actual. |
| `GET` | `/users/{user_id}` | Si | Obtiene un usuario si hay permiso. |
| `PATCH` | `/users/{user_id}` | Si | Actualiza username, display name, bio, rol o estado. |
| `PATCH` | `/users/{user_id}/password` | Si | Cambia password. Para uno mismo exige password actual. Cierra las demás sesiones. |
| `GET` / `DELETE` | `/users/{user_id}/sessions` | Si | Sesiones abiertas de un usuario que gestionas, o cerrarlas todas. |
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

El router `/admin/*` se retiró en el 1.10 y responde 404. La operación se hace en el backoffice (`/backoffice`).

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
- `access_rules`: opcional, lista JSON de reglas del clip (`subject`, `user_id` si `subject` es `user`, `effect`, `action`). Ver [api.md](docs/notes/api.md).
- `category_ids`: lista de UUID.
- `tags`: lista de strings, máximo configurado en Configuración › Vídeos.

Flujo:

1. La API valida usuario, metadata, MIME type, tamano y duracion.
2. Guarda el original en `VIDEO_STORAGE_PATH`.
3. Crea el video en base de datos con `processing_status=pending` y, en la misma transacción, el evento
   `videos.clip.created` en el outbox.
4. Responde `201` sin esperar a FFmpeg.
5. El orquestador arranca el flujo `media.clip.processing` y el rol worker ejecuta sus dos pasos:
   procesar (pasa el vídeo a `processing`, genera variantes y miniatura y lo marca `ready`) y avisar a Discord.
6. Si falla, guarda una fila en `video_processing_errors`. Un fallo temporal deja el vídeo en `pending` hasta el
   siguiente reintento de «Orquestación»; el último, o un original ausente o ilegible, lo deja en `failed`.

El rol worker debe compartir el mismo volumen de vídeos que la API. El flujo se sigue en el backoffice,
en «Flujos» y «Flujos muertos».

Ver logs del rol worker:

```bash
docker compose -f docker-compose.dev.yml logs -f supervisor
```

Reintentar procesado como super admin:

```bash
curl -X POST http://localhost:8000/videos/<video_id>/processing/retry \
  -H "Authorization: Bearer <super-admin-token>"
```

El reintento solo acepta vídeos `failed` (409 en `pending`, `processing` o `ready`). Borra variantes, miniatura y
temporales del vídeo, conserva el original, deja el estado en `pending` y arranca otra vez el flujo de procesado.

## Idempotencia

`POST /videos` acepta:

```http
Idempotency-Key: <clave-unica-del-cliente>
```

Comportamiento:

- Misma key + mismo usuario + mismo payload: devuelve la misma respuesta guardada.
- Misma key + payload diferente: `409 Conflict`.
- Key en blanco: `400 Bad Request`.
- Request aun en proceso: `409 Conflict`. Si lleva mas de 15 minutos sin terminar (la API se apago a mitad), la repeticion
  se atiende como una subida nueva.
- El clip se guardo pero la respuesta no llego a montarse: la repeticion devuelve ese clip, sin crear otro.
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

- `INFO`: requests correctas, login/register correctos, subida, flujos y órdenes, procesado terminado.
- `WARNING`: errores esperados de cliente, credenciales invalidas, conflictos de idempotencia.
- `ERROR`: respuestas `5xx`.
- `EXCEPTION`: fallos con traceback, como NATS caído, FFmpeg fallando o errores no controlados.

Los procesos del rol worker rellenan `worker`, `job_id` y `video_id`. El procesado registra `owner_id`,
`username`, estado anterior y nuevo, duración y error.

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

Tests de base de datos en MySQL, MariaDB y PostgreSQL reales, en contenedores temporales (necesita Docker):

```bash
./run engines            # los tres
./run engines postgres   # uno: mysql, mariadb o postgres
```

Test de integracion del bus de eventos (NATS JetStream), opt-in. Usa un NATS propio (`nats-test`, profile
`test` del compose de desarrollo), vacío en cada arranque y separado del consumidor `jobs` real (B-129):

```bash
docker compose -f docker-compose.dev.yml --profile test up -d nats-test
NATS_INTEGRATION_URL=nats://localhost:4223 ./run test -m integration tests/integration/test_nats_event_bus.py
```

Test de integracion de la caché de la ACL (Redis), opt-in. Usa una base de Redis que el stack no use (la vacía):

```bash
REDIS_INTEGRATION_URL=redis://host:6379/15 ./run test -m integration tests/integration/test_redis_decision_cache.py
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
- Tests de integracion end-to-end con MySQL y NATS reales y worker ejecutando FFmpeg.
- Contador de visualizaciones.
- Asociacion opcional entre videos y juegos de Steam.
- Subida por chunks si los limites actuales de archivo/proxy se quedan cortos.
