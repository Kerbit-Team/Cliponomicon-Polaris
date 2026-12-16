# Avisos pendientes para publicar V2

Lo que hay que contar a devops, al frontend y en el changelog cuando se publique V2. Salen de las
notas de sesión de los pasos 0.7 a 1.7b (recogidas el 2026-11-27). **No consta que se hayan
comunicado**: cuando se comunique uno, se tacha (`~~…~~`) con la fecha, y al publicar V2 este
fichero se vacía. Un paso nuevo que cambie algo de esto lo añade aquí en su MR.

## Para devops

**CI**
- El comando de tests es `pytest -m "unit or http or db"` (marcador `db` desde el paso 0.7), más
  `lint-imports`; `./run check` hace lo mismo.

**Compose de producción** (son de devops; los de este repo se borraron el 2026-11-27, B-092)
- Ya no hay `docker-compose.yml`, `docker-compose-reverse-proxy.yml` ni `deploy/nginx/` en el repo,
  ni las variables `API_DOMAIN`, `LETSENCRYPT_EMAIL`, `NGINX_*` y `PROXY_NETWORK_NAME`. Lo que
  hacían y su compose debe cubrir: Nginx delante de la API con TLS (Let's Encrypt), subidas de hasta
  600 MB (`client_max_body_size`), el backoffice en `/backoffice/` servido por la propia API,
  MySQL y NATS sin puertos publicados, y un volumen de vídeos compartido por `api` y los
  workers. El último estado está en el historial de git.
- Servicio `nats` con JetStream en disco y su volumen, y `NATS_URL` en `api` y en el worker (1.5b).
- El rol worker: `app worker` (supervisor, 1.7a) arranca relay del outbox, orquestador y ejecutores
  de trabajos. Mientras se prueba, también existen por separado `app worker relay`,
  `app worker orchestrator` y `app worker jobs` (1.5c, 1.6a, 1.6b).
- `stop_grace_period` del contenedor del supervisor mayor que su «Espera del apagado» (5 min por
  defecto). En el compose de desarrollo, un solo servicio `supervisor` con 6 min sustituye a `relay`,
  `orchestrator` y `jobs` (1.7c).
- Migración `worker_nodes` (1.7c): los supervisores anotan en ella su latido cada 10 s.
- Sin RQ (1.8b): sobra el servicio `worker` (`jaimito_worker`, `python -m app.workers.video_processing`);
  el procesado lo hace el rol worker. El paquete `rq` ya no está en la imagen.
- Redis sigue en el stack, sin uso hasta las cachés de V2 (decisión 24).
- Tras actualizar desde V1, con el rol worker en marcha, ejecutar una vez `app media resume-processing`
  para que los clips que estaban en cola de RQ se procesen (1.8b).
- Ya no hay siembra del super admin en el arranque: sobran `SUPER_ADMIN_USERNAME` y
  `SUPER_ADMIN_PASSWORD`; el primero se crea con `app create-superuser` (1.1).
- El backoffice viejo ya no existe: sobran su servicio, el bloque de `BACKOFFICE_DOMAIN` en Nginx
  y las variables `BACKOFFICE_*` (2026-11-25).

**Variables**
- Nueva `ENCRYPTION_KEY` (`app generate-key`): secreta, distinta de `SECRET_KEY`, y hay que
  guardarla con los backups; sin ella no se descifran los ajustes secretos (1.3a).
- 30 variables pasan al backoffice y 5 dejan de leerse; la lista está en el `README.md` ›
  Configuración desde el backoffice (1.3a y 1.3b). `MAX_VIDEO_REACTIONS_PER_USER` desaparece.

**Imagen**
- +1,3 MB y una descarga de Maven Central al construir (el renderizador de Mateu, con checksum)
  (1.2).

- Migración `auth_sessions` (1.9a): una fila por inicio de sesión.
- La cookie del refresh token lleva `Secure` cuando la API ve la petición por HTTPS. Detrás del proxy con TLS,
  Uvicorn tiene que fiarse de sus cabeceras: `--proxy-headers` y `--forwarded-allow-ips` con la IP del proxy (o la
  variable `FORWARDED_ALLOW_IPS`). Si no, la cookie sale sin `Secure` (1.9a).
- Si frontend y API van en subdominios distintos del mismo dominio, poner ese dominio en Configuración › Sesión ›
  «Dominio de la cookie». Si van en dominios distintos, cambiar «Entrega del refresh token» a `body` (1.9a).

**Al desplegar**
- Migrar y reiniciar todos los procesos a la vez: un proceso con el código viejo no puede escribir
  `worker_events` ni la auditoría tras la migración de B-125 (1.5d).
- La migración de B-134 borra la tabla `worker_events` con su histórico. Quien quiera conservarlo hace una copia de
  la base antes de actualizar; el `downgrade` la recrea vacía.

## Para el frontend

Cambios de contrato HTTP (detalle en [api.md](api.md)):
- Subida demasiado pequeña o demasiado corta: 400 con el tamaño o la duración y el límite (1.3b).
- MIME no admitido: el mensaje es `Video type is not allowed` (1.3b).
- El enum de roles se llama `Role` en el OpenAPI (antes `UserRole`); los valores no cambian (0.6).
- «Reprocesar» (`POST /videos/{id}/processing/retry`) solo acepta vídeos `failed`: uno `pending` o `processing` da
  409 `Video processing is still in progress` (1.8a). Antes se aceptaba todo lo que no fuera `ready`.
- La subida ya no responde 503 si la cola de procesado no está (1.8a).
- Repetir una subida con la misma `Idempotency-Key` deja de dar 409 cuando la primera lleva 15 minutos sin terminar: se atiende
  como una subida nueva. Si el clip llegó a guardarse, la respuesta es ese clip.
- `/admin/queue/*` desaparece con RQ y responde 404 (1.8b).
- Todo `/admin/*` responde 404 desde el 1.10. Lo que hacía está en el backoffice; para la API, `/videos`, `/users` y
  `/videos/{id}/processing/retry`.
- Sesiones (1.9a):
  - el refresh token va por defecto en una cookie `httpOnly` (`Path=/auth`): `refresh_token` llega `null` en el
    cuerpo de `/auth/login`, `/auth/refresh` y `POST /auth/oidc/callback`. Las peticiones a `/auth/*` tienen que
    mandar la cookie (`credentials: "include"` si el frontend está en otro origen);
  - `POST /auth/refresh` sin cuerpo usa la cookie. Cada refresh token vale una vez: reutilizar uno viejo da 401 y
    cierra la sesión. Excepción: durante 30 s tras renovar, el token anterior sirve una vez más (dos pestañas que
    renuevan a la vez); el margen se cambia en Configuración › Sesión;
  - `POST /auth/login` admite `remember_me`;
  - nuevo `POST /auth/logout` (204);
  - el callback OIDC por GET redirige al frontend solo con `code` y `return_to`, sin tokens (1.9b, B-003). El
    frontend lo canjea con `POST /auth/oidc/exchange {code}` antes de 1 min y recibe lo mismo que en el login.
    Un código usado dos veces cierra la sesión;
  - si la cuenta está desactivada, ese callback redirige con `error=inactive_user` (antes, un 403 en JSON). Los demás
    fallos siguen con `error=oidc_login_failed`;
  - los refresh tokens anteriores dan 401;
  - el token de acceso lleva `sid`. Nuevos `GET /auth/sessions` (con `current`), `DELETE /auth/sessions/{id}` y
    `DELETE /auth/sessions?keep_current=true`, y `GET`/`DELETE /users/{id}/sessions` para admins (1.9c);
  - cambiar la contraseña cierra las demás sesiones del usuario, y desactivarlo las cierra todas (1.9c).

## Para el changelog de V2

- **Antes de actualizar, terminar todos los procesos y apagar** (decisión 22: corte directo, sin
  compatibilidad con RQ).
- **Guardar los valores actuales del `.env`** para meterlos a mano en el backoffice tras
  actualizar: OIDC, CORS, Steam y Discord (decisión 32c; inventario en B-064).
- OIDC ya no admite `super_admin` como rol por defecto, y Discord no envía si falta la «URL
  pública» (1.3b).
- El ajuste «Procesado › Reintentos si falla» desaparece: los reintentos del procesado son los de «Orquestación», y
  «Tiempo máximo por trabajo» pasa a ser el límite de cada paso de FFmpeg (1.8a).
- Un clip que falla vuelve a `pending` mientras quedan reintentos; solo queda `failed` tras el último o si el
  original falta o no se puede leer (1.8a).
- La pantalla «Cola» del backoffice desaparece con RQ; el procesado se sigue en «Flujos» y «Flujos muertos»
  (1.8b). Tras actualizar, ejecutar `app media resume-processing` para los clips que quedaron en cola.
- Sesiones con «Recuérdame» y cierre de sesión. El refresh token va en una cookie `httpOnly` y cambia en cada uso.
  Al actualizar, todos los usuarios tienen que volver a iniciar sesión una vez. `app reset-password` cierra todas
  las sesiones del usuario. En Configuración › Sesión, «Duración del token de refresco» se sustituye por las
  duraciones con y sin «Recuérdame» y un tope (1.9a).
- El inicio de sesión con OIDC ya no pone tokens en la URL: el navegador vuelve con un código de un solo uso que el
  frontend canjea (1.9b, B-003).
- Lista de sesiones abiertas y cierre de cada una, desde la API y en la pantalla «Sesiones» del backoffice. El
  backoffice tiene «Recuérdame» y ya no caduca a los 15 minutos. Cambiar la contraseña o desactivar una cuenta cierra
  sus sesiones. Una tarea diaria borra las sesiones cerradas hace más de 30 días (1.9c).
- Se retira la API `/admin/*`, que usaba el backoffice antiguo: sus funciones están en el backoffice nuevo (1.10).
- Fusión de una cuenta local con una SSO desde la pantalla «Fusionar cuentas» del backoffice, solo para super admin.
  Se elige qué cuenta se queda y el valor final de cada campo. Clips, favoritos, vistos, reacciones, comentarios,
  reglas de acceso y enlaces pasan a la cuenta que se queda, sin repetidos; en un choque de reglas gana el bloqueo. La
  cuenta resultante solo entra por SSO, y las dos pierden sus sesiones (B-082).

## ACL, fase B (B-068, 2026-11-28)

- **Frontend:** `is_registered_only` desaparece de la subida, de `PATCH /videos/{id}` y de las respuestas.
  La subida acepta `access_rules`: una lista JSON de `{subject, user_id?, effect, action}`, guardada con el clip.
  Un clip sin permiso de ver devuelve 403 en el detalle, los ficheros y las reacciones, y no aparece en `/videos`
  ni en «Mis favoritos».
- **Evento:** `videos.clip.created` deja de llevar `is_registered_only`.
- **Devops:** la migración `e8b3d6f2a9c1` convierte cada clip `is_registered_only` en la regla «anónimos, bloquear, ver»
  y borra la columna; su downgrade lo deshace.

## ACL, fase C (B-068, 2026-11-29)

- **Frontend:** rutas nuevas `GET`, `POST /videos/{id}/access-rules` y `DELETE /videos/{id}/access-rules/{rule_id}`
  para que el dueño (o un admin) gestione las reglas de su clip ([api.md](api.md) › Vídeos). La subida rechaza con 422
  una regla que nombra un usuario que no existe.
- **Backoffice:** pantalla «Reglas de acceso» para las reglas de instancia, categoría, tag y clip; el detalle de
  «Vídeos» muestra las del clip.

## ACL, fase D (B-068, 2026-11-29)

- **Devops:** la API usa Redis (`REDIS_URL`) para la caché de las decisiones de la ACL: claves
  `cliponomicon:access:*`, todas con TTL (5 min las respuestas, 1 día la generación). Sin Redis la API sigue
  funcionando con MySQL: lo anota en el log como `Access decision cache unavailable` y no vuelve a probar en 30 s. La
  primera petición tras la caída puede tardar lo que tarde en fallar la conexión (en el stack de desarrollo, unos 7 s,
  porque el nombre `redis` deja de resolverse).
- **Tests:** test de integración nuevo con `REDIS_INTEGRATION_URL`, opcional como los de MySQL y NATS.

## Enlaces temporales, fase A (B-069, 2026-11-29)

- **Frontend:** rutas nuevas para que el dueño de un clip (o un admin) gestione sus enlaces temporales:
  `POST`, `GET /videos/{id}/links`, `DELETE /videos/{id}/links/{link_id}` y `GET /me/links` ([api.md](api.md) ›
  Vídeos). El código del enlace llega solo en la respuesta del `POST`: hay que enseñarlo o copiarlo entonces, porque
  después no se puede recuperar. Las rutas para abrir un enlace (`/links/{code}`) llegan después.
- **Backoffice:** sección nueva «Acceso» en Configuración, con la duración por defecto y la máxima de los enlaces, y
  los días que se guardan los caducados o revocados.
- **Devops:** migración nueva `f3c9a1d7b5e2` (tabla `temporary_links`), con `downgrade`.

## Enlaces temporales, fase B (B-069, 2026-11-29)

- **Frontend:** rutas nuevas para abrir un enlace, sin el id del clip en la URL ([api.md](api.md) › Enlaces
  temporales): `GET /links/{code}` (el clip, con `link_actions` y `link_expires_at`), sus ficheros (`/stream`,
  `/thumbnail`, `/download`, `/clip`) y sus reacciones y favorito. Hace falta una página «clip desde un enlace» que use
  solo esas rutas: las de `/videos/{id}` siguen la ACL normal y pueden dar 403 a quien llega por el enlace. Cualquier
  fallo del enlace es `404 Link not found`.

## Enlaces temporales, fase C (B-069, 2026-11-29)

- **Backoffice:** pantalla «Enlaces temporales» (admins), con todos los enlaces, su estado y sus usos, y «Revocar».
  Tarea programada nueva «Purga de enlaces temporales caducados o revocados» (`access.links.purge`, cada día a las
  04:15 en la zona de Configuración › Orquestación): borra los que caducaron o se revocaron hace más de los días de Configuración › Acceso (30 por defecto).

## Vistos, comentarios y miniatura, fase A (B-070, 2026-11-29)

- **Frontend:** vistos por usuario ([api.md](api.md) › Vídeos):
  - `POST /videos/{id}/views` al empezar la reproducción, con `origin` y `device` (`POST /links/{code}/views` desde un
    enlace);
  - `PUT`/`DELETE /videos/{id}/seen` y `POST /videos/seen` para marcar a mano;
  - `seen` y `seen_at` en `GET /videos`, `GET /videos/{id}`, `GET /links/{code}` y «Mis favoritos», `null` sin sesión;
  - filtro `GET /videos?seen=false` para «sin ver» (401 sin sesión).
- **Devops:** migración nueva `a4d8e2f6c1b3` (tabla `video_views`), con `downgrade`.

## Vistos, comentarios y miniatura, fase B (B-071, 2026-11-29)

- **Frontend:** comentarios lineales ([api.md](api.md) › Vídeos):
  - `GET`/`POST /videos/{id}/comments`, `PATCH`/`DELETE /videos/{id}/comments/{comment_id}`, y `GET`/`POST
    /links/{code}/comments` desde un enlace;
  - cada comentario trae `can_edit` y `can_delete` para quien llama; un borrado llega con `deleted: true` y
    `text: null`, en su sitio, para mostrar «comentario eliminado»;
  - `comment_count` en `GET /videos`, `GET /videos/{id}`, `GET /links/{code}` y «Mis favoritos».
- **Backoffice:** pantalla «Comentarios» (admins), con búsqueda y «Borrar». Ajuste nuevo en Configuración ›
  Interacciones: longitud máxima de un comentario (2000).
- **Devops:** migración nueva `b7e1c4a9d2f5` (tabla `video_comments`), con `downgrade`.

## Vistos, comentarios y miniatura, fase C (B-074, B-128, 2026-11-29)

- **Frontend:** cambiar la miniatura ([api.md](api.md) › Vídeos):
  - `PUT /videos/{id}/thumbnail` con JSON `{at_seconds}` o multipart con `image`; `DELETE` vuelve a la de por defecto;
  - responden 202: el cambio lo hace el worker. Mientras, el detalle trae `thumbnail_status: "pending"` y la miniatura
    anterior; al acabar, `ready` o `failed` con `thumbnail_error`;
  - `thumbnail_url` lleva ahora `?v=<n>`, que sube con cada cambio: hay que usarla tal como llega para no ver la
    anterior de la caché.
- **Backoffice:** sección nueva «Miniaturas» en Configuración: instante por defecto (0 s) y tamaño máximo de una imagen
  subida (5 MB).
- **Devops:** migración nueva `c2d9f5b8e4a1` (columnas de miniatura en `videos`), con `downgrade`. Carpetas nuevas en
  el almacenamiento de vídeos: `thumbnail_uploads/` y `thumbnail_tmp/`. Hay que reiniciar el worker para que tenga los
  trabajos nuevos.
- **Changelog:** la miniatura del procesado es ahora el primer fotograma (antes, el segundo 1), y un clip de 1 s o
  menos ya no falla al procesarse (B-128). Las miniaturas que ya existen no cambian.

## Clipeadores, carrusel y Discord, fase A (B-073, 2026-11-29)

- **Frontend:** perfiles de clipeador ([api.md](api.md) › Clipeadores):
  - `GET /clippers` y `GET /clippers/{user_id}`, sin sesión; `?q=` busca por nombre. Solo cuentan los clips `ready`
    que puede ver un visitante sin cuenta;
  - `GET /clippers/{user_id}/avatar`, sin sesión, mientras el usuario es clipeador;
  - `PUT`/`DELETE /me/clipper/star-clip` para el clip estrella;
  - los números se ponen al día en segundo plano, unos segundos después de cada cambio.
- **Devops:** migración nueva `d5a8c3e1f7b2` (tabla `clipper_profiles`), con `downgrade`. La tabla nace vacía: la
  llena la tarea `clippers.profiles.rebuild` esa noche, o «Ejecutar ahora» en «Tareas programadas» del backoffice.
  Hay que reiniciar el worker para que tenga los trabajos nuevos.
- **Backoffice:** tarea programada nueva, «Reconstrucción de los perfiles de clipeador», cada noche a las 03:45.
- **Changelog:** perfiles de clipeador con número de clips, categoría estrella y clip estrella.

## Clipeadores, carrusel y Discord, fase B (B-078, 2026-11-29)

- **Frontend:** `GET /carousel`, sin sesión ([api.md](api.md) › Carrusel): `{date, items}`, hasta 5 clips como en
  `/videos`, en su orden. Cambia cada día a las 00:00 (Europe/Madrid por defecto).
- **Backoffice y devops:** la zona horaria por defecto de las tareas programadas (Configuración › Orquestación) pasa
  de UTC a Europe/Madrid. Una instancia que ya guardó esa sección conserva su valor; si no, todas las tareas pasan a
  leerse en hora de Madrid, también la purga de flujos (03:30), la de sesiones (03:45), la de enlaces (04:15) y la
  reconstrucción de clipeadores (03:45). Tarea programada nueva «Selección del carrusel del día», a las 00:00. Sin
  migración. Hay que reiniciar el worker para que tenga el trabajo nuevo.
- **Changelog:** carrusel diario con hasta 5 clips públicos al azar.

## Clipeadores, carrusel y Discord, fase C (B-079, B-102, B-046, 2026-11-29)

- **Frontend:** los avisos de Discord enlazan `GET /share/{id}` ([api.md](api.md) › Compartir), que manda a las
  personas a la página del clip en el frontend. Hay que confirmar con el equipo del frontend la ruta de esa página
  (p. ej. `/clips/{id}`); se pone en Configuración › Aviso en Discord › «Página de un clip en el frontend».
- **Devops:**
  - Migración nueva `e7b4d2a9c6f3` (tabla `notification_deliveries`). Hay que reiniciar el worker.
  - La orden `media.discord.notify` pasa a llamarse `notifications.discord.clip_ready`. Una orden con el nombre viejo
    que quede en la cola durante el despliegue no tiene quién la ejecute: su flujo muere y ese aviso se pierde. Como
    mucho, uno por clip que estuviera procesándose.
  - `/share/*` tiene que ser accesible desde internet, igual que `/clip/*`, para que Discord lea la tarjeta y el vídeo.
- **Backoffice:** Configuración › Aviso en Discord tiene dos campos nuevos: el webhook del carrusel y la página de un
  clip en el frontend. «URL pública de los clips» pasa a llamarse «URL pública de la API», con el mismo valor. Comando
  nuevo `app discord-probe <clip>` para probar la tarjeta en un canal antes de activar los avisos.
- **Changelog:** el aviso de Discord muestra el clip con su vídeo y su miniatura, una sola vez por clip, y hay un mensaje
  diario con el carrusel.

## Arreglos pequeños (B-004, B-106, 2026-11-29)

- **Frontend:** subir (`POST /videos`) o editar (`PATCH /videos/{id}`) un clip con un id de categoría o de tag que no
  existe responde 422 en vez de 500: `{"detail": "Unknown categories or tags", "category_ids": [...], "tag_ids": [...]}`,
  con los ids que no existen. No se guarda nada.
- **Changelog:** un id de categoría o de tag que no existe ya no da un error interno al subir o editar un clip.

## Mateu 3.0.11 con el renderizador Primer (2026-11-30)

- **Devops:** la imagen descarga `io.mateu:mateu-primer:3.0.11` (con su checksum) en lugar de `mateu-vaadin:3.0.6`, y
  `MATEU_UI` apunta a `/opt/mateu/mateu-primer.jar`; `mateu-ui` pasa a la 3.0.11. Primer no carga nada de fuera, así que
  no hace falta abrir salida a ningún CDN.
- **Changelog:** el backoffice cambia de aspecto (renderizador Primer, el estilo de GitHub).

## Copias de seguridad, fase A (B-080, 2026-12-01)

- **Devops:** la imagen instala el cliente de MySQL de Oracle 8.4.13 (`mysqldump`): cuatro paquetes `.deb` de
  `repo.mysql.com` fijados por URL y checksum. Oracle solo los publica para amd64, así que la imagen deja de
  construirse en arm64.
- **Devops:** las copias las escribe el worker (el contenedor del supervisor) en una carpeta montada en él, por ejemplo
  un volumen o un disco en `/backups`. La API no necesita verla. La ruta se da de alta en «Destinos de copias».
- **Devops:** el volcado usa el usuario de MySQL de la aplicación (`DATABASE_URL`), con `--single-transaction`, sin
  bloquear tablas: le bastan `SELECT`, `SHOW VIEW` y `TRIGGER` sobre su base, que ya tiene un usuario propietario.
- **Devops:** migración `099be87a6a11`: tablas `backup_destinations` y `backup_copies`.
- **Changelog:** copias de seguridad de la base de datos, solo para super admin. En «Destinos de copias» se da de alta
  una carpeta del worker y se marca «Para la base»; el worker comprueba que puede escribir en ella. Una tarea diaria
  (03:30, cambiable en «Tareas programadas») vuelca la base comprimida en `<carpeta>/<instancia>/database/` y borra las
  copias que pasan del máximo. Ajustes nuevos en «Copias de seguridad»: nombre de la instancia y copias que se guardan.

## Copias de seguridad, fase B (B-080, 2026-12-02)

- **Devops:** migraciones `b3e8f1c6a2d4` (`flow_steps.alive_at`) y `c7d2a9e4f1b8` (`backup_copies.chain_id`).
- **Devops:** el worker lee el almacenamiento de vídeos (ya lo monta) y escribe la copia en la carpeta de destino
  «Para vídeos», que también va montada en él. Una copia completa ocupa lo mismo que `originals`, `variants` y
  `thumbnails`, y al empezar una cadena nueva conviven dos durante un rato: hay que contar con el doble.
- **Evento:** `worker.job.running`, «sigo trabajando» de un trabajo largo para el orquestador.
- **Changelog:** copia semanal de los vídeos (domingo a las 04:30, cambiable en «Tareas programadas»), con su propio
  volcado de la base. La primera es completa y las siguientes copian solo lo nuevo y anotan lo borrado, hasta «Copias de
  vídeos»; entonces empieza una cadena nueva y la anterior se borra cuando termina. Cada copia lleva un `manifest.json`
  con los checksums. Se marca el destino con «Para vídeos» en «Destinos de copias».
- **Changelog:** un trabajo largo ya no se da por fallido al pasar «Orquestación › Sin respuesta»: avisa de que sigue
  vivo, y el plazo cuenta desde el último aviso.

## Copias de seguridad, fase C (B-080, 2026-12-08)

- **Devops:** sin migraciones: el estado nuevo `deleting` cabe en la columna `backup_copies.status`.
- **Evento:** `backups.copies.deletion_requested` y la orden `jobs.backups.copies.delete`.
- **Changelog:** pantalla «Copias de seguridad» (Operación, solo super admin): cada copia con su fecha, tipo, destino,
  tamaño, estado, cómo salió el volcado de la base de una copia de vídeos, su cadena y el comando para restaurarla
  (`app restore "<ruta>"`, que llega en la fase D y se ejecuta en el worker). «Borrar» pide confirmación y queda en
  la auditoría. De vídeos se borra la cadena entera (seleccionando su copia completa) o su última copia. La fila pasa a
  «Borrando» hasta que el worker borra los ficheros; si no puede (por ejemplo, el disco no está montado), queda con el
  error y se puede volver a borrar.

## Copias de seguridad, fase D (B-080, 2026-12-08)

- **Frontend:** en mantenimiento, todas las rutas responden `503` con `{"detail": "En mantenimiento"}` y la cabecera
  `Retry-After: 60` (con las cabeceras CORS de siempre), salvo `/health` y `/version`. Conviene enseñar un aviso de
  mantenimiento y reintentar pasado ese tiempo.
- **Devops:** sin migraciones. `app restore "<ruta>"` se ejecuta en el contenedor del worker (el que monta los
  destinos) y es interactivo: pide escribir el nombre de la instancia. Carga la base con el usuario de la aplicación
  (`DATABASE_URL`), que necesita poder borrar y crear tablas en su base, y aplica las migraciones él mismo.
- **Devops:** la marca de mantenimiento vive en NATS, en el bucket JetStream `maintenance` (stream `KV_maintenance`),
  que se crea la primera vez. Si NATS no responde, la API y los workers cuentan como que no hay mantenimiento.
  `/health` sigue en 200 durante el mantenimiento, para que el orquestador de contenedores no reinicie la API.
- **Changelog:** restauración de copias de seguridad por comando, `app restore "<ruta>"`, con modo mantenimiento:
  comprueba los checksums antes de tocar nada, pide el nombre de la instancia, espera a los trabajos en marcha, guarda
  una copia de la base actual, carga la copia (y sus vídeos), migra y vuelve a abrir. `app maintenance on|off|status`
  pone o quita el mantenimiento a mano.

## Límites entre módulos (B-086, B-104, 2026-12-15)

- **Devops:** las líneas de log del procesado (`Video processing started`, `failed` y `completed`) ya no llevan `username=`
  del dueño del clip; conservan `owner_id=`. Sin migraciones ni variables nuevas.

## MariaDB y PostgreSQL (B-096, 2026-12-15)

- **Devops:** Polaris funciona también con MariaDB 11.8 y PostgreSQL 17, según `DATABASE_URL`
  ([README](../../README.md#motores-de-base-de-datos)). Una instancia de MySQL no tiene que cambiar nada: la migración nueva
  no hace nada en ella.
- **Devops:** la imagen trae ahora los programas de copias de los tres motores y pesa unos 110 MB más. Paquete nuevo:
  `psycopg[binary]`.
- **Devops:** `./run engines` pasa los tests de base de datos en los tres motores. Necesita Docker y tarda alrededor de minuto y
  medio, sin contar la primera construcción de la imagen. Conviene añadirlo a la CI además de `./run check`.
- **Devops:** `app restore` rechaza un volcado de otro motor antes de tocar nada.
- **Changelog:** soporte de MariaDB y PostgreSQL, con sus copias de seguridad y su restauración.

## Avatares de más de 64 KB (2026-12-15)

- **Devops:** migración `a3d9f5c1e7b4`. En MySQL y MariaDB reescribe `users` y `video_categories` para ampliar sus columnas de
  imagen, y las bloquea mientras dura; con pocas filas es un momento. En PostgreSQL no hace nada.
- **Changelog:** subir un avatar de entre 64 KB y 2 MB ya no da un error 500 en MySQL.

## Contraseña de la base con caracteres especiales (2026-12-15)

- **Devops:** la contraseña de `DATABASE_URL` ya puede llevar `@`, `:`, `/` o `%`, codificados (`%40`, `%3A`, `%2F`, `%25`). Antes,
  las migraciones fallaban y la API no arrancaba.

## Espacio ocupado (B-077, 2026-12-15)

- **Devops:** migración `b8e4c2a7d1f6`, que añade la columna `videos.storage_bytes` vacía. Después, ejecutar una vez
  `app media measure-files` en el contenedor de la API para medir los clips que ya existen; puede ser con la instancia en marcha.
- **Changelog:** el backoffice muestra lo que ocupa cada vídeo, el total y lo que queda libre en el disco, y la lista de
  vídeos se ordena al pulsar el título de una columna.

## Mateu 3.0.25 (2026-12-16)

- **Devops:** la imagen descarga `io.mateu:mateu-primer:3.0.25`, con su checksum nuevo. `mateu-ui` pasa a la 3.0.25 y FastAPI a la
  0.165.1, que es la mínima que pide.
- **Changelog:** el backoffice ya no pide la contraseña dos veces al volver a entrar después de «Cerrar sesión».
