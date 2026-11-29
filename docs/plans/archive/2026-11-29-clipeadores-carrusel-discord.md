# Clipeadores, carrusel y Discord

**Estado:** HECHO 2026-11-29, archivado
**Backlog:** B-073, B-078, B-079, B-102, B-046 · **Requisitos:** RF-05, RNF-07, RNF-09 · **Conduce:** SrSpooderman

| Fase | Se ocupa de | Necesita | Estado |
|---|---|---|---|
| A | Clipeadores: módulo `clippers`, proyección, rutas y reconstrucción al cambiar la ACL | — | `HECHA (2026-11-29)` |
| B | Carrusel: módulo `discovery`, tarea diaria, caché en Redis y `GET /carousel` | — | `HECHA (2026-11-29)` |
| C | Discord: módulo `notifications`, `GET /share/{id}`, prueba real y avisos | B (aviso del carrusel) | `HECHA (2026-11-29)` |

## El encargo

> «mergeada, vamos con clipeadores, carrusel y Discord» (SrSpooderman, 2026-11-29), tras cerrar el plan de vistos,
> comentarios y miniatura. Es el siguiente paso de la fase 2 de [2026-11-24-fases-v2.md](../2026-11-24-fases-v2.md).

### Respondido al escribir el plan (2026-11-29)

- **Organización:** un plan con tres fases, una rama y una MR por fase. Discord va el último porque anuncia el carrusel
  y empieza por una prueba real.
- **Módulos:** se crean los tres de la decisión 4: `clippers`, `discovery` y `notifications`. Discord sale de `media`
  y pasa a `notifications`, lo que cierra B-102.

**Clipeadores (B-073):**

- **De dónde salen los datos:** una tabla propia de `clippers`, una proyección, que se mantiene con eventos y órdenes.
  Cada módulo es dueño de sus tablas (decisión 2), así que `clippers` no consulta las de `videos`: pide los datos por
  `videos.public` y la ACL por `access.public`.
- **Qué cuenta:** solo los clips que puede ver un visitante anónimo (`can(None, view)`), para que el perfil nunca revele
  clips ocultos. El listado y cada perfil se leen sin sesión. Un clipeador cuyos clips están todos ocultos no aparece.
- **Cambios de la ACL:** `access` emite un evento nuevo, `access.rules.changed`, al crear o borrar cualquier regla. Un
  flujo lanza `jobs.clippers.profiles.rebuild`, que recuenta todos los perfiles. Solo corre una reconstrucción a la
  vez. Los cambios de un clip (queda listo, se edita o se borra) recuentan al momento solo el perfil de su dueño.
- **Clip estrella:** `PUT /me/clipper/star-clip {video_id}` admite uno de sus clips que pueda ver un anónimo; otro da
  422. Si la ACL lo oculta después, el perfil no lo muestra pero guarda la elección, y vuelve a salir si vuelve a ser
  público. Si se borra, queda vacío (decisión 35).

**Carrusel (B-078):**

- **Clip público:** el que puede ver un anónimo (`can(None, view)`), la misma prueba que los clipeadores. Si además se
  puede insertar se mira solo al avisar a Discord.
- **Cambio de día:** a las 00:00 de Europe/Madrid. El planificador ya lee los cron en una zona por instancia
  (Configuración › Orquestación); su valor por defecto pasa de UTC a Europe/Madrid. Las instancias que ya lo guardaron
  conservan su valor. La purga de enlaces pasa a leerse como 04:15 de esa zona, y se corrige su documentación. La
  clave de Redis es la fecha en esa zona.
- **Lectura:** `GET /carousel`, sin sesión. Cada clip trae lo mismo que un elemento del listado de clips, con `seen` y
  `seen_at` si hay sesión. Al leer se quitan los que ya no son públicos o se han borrado (decisión 37).

**Discord (B-079):**

- **Prueba real (decisión 43):** la fase C construye primero `GET /share/{id}` y un comando de prueba. El usuario la
  ejecuta contra un canal de prueba y una URL que Discord pueda alcanzar, y cuenta qué muestra Discord (si reproduce el
  vídeo, límites de tamaño). La fase sigue con sus resultados.
- **Entrega del mp4:** `og:video` apunta a una ruta pública de fichero que comprueba que un anónimo puede ver e insertar
  el clip y lo sirve con `FileResponse`, como las demás rutas de ficheros. B-040 (`X-Accel-Redirect`) sigue abierta para
  devops y cubre también esta ruta.
- **Aviso de clip nuevo:** una sola vez, al terminar el procesado, si en ese momento un anónimo puede verlo e
  insertarlo. Un clip que se hace público después no se anuncia. Nunca más de un aviso por clip, lo que cierra B-046.
- **Webhooks:** una sola sección, Configuración › Discord, que pasa a `notifications` con la misma clave para que no se
  pierda lo guardado: activado, webhook de clips nuevos (el de hoy), webhook del carrusel (vacío = sin aviso) y la URL
  pública base. Los webhooks siguen cifrados.
- **Aviso del carrusel:** un mensaje tras la selección de cada día, con un enlace `/share/{id}` por clip, y solo los
  clips que además se pueden insertar. Si no queda ninguno, no se publica nada.

### Respondido a mitad de trabajo

Al abrir la fase A (2026-11-29):

- **Qué clips cuentan:** solo los procesados (`ready`) y públicos. El perfil aparece cuando el primer clip queda listo,
  no al subirlo; un clip fallido no cuenta nunca.
- **Un cambio de la ACL durante una reconstrucción:** se pierde, porque solo corre una a la vez. Lo cubre una
  reconstrucción programada cada noche a las 03:45, que también arregla lo que ningún evento alcanza (una categoría
  borrada). Una regla de un solo clip recuenta solo a su dueño, así que las reconstrucciones enteras son raras.
- **`GET /clippers`:** primero los que más clips públicos tienen y después por nombre. `?q=` busca en el nombre de
  usuario y en el nombre visible. Paginado con `limit`/`offset` y `total`, como `/videos`.
- **Campos:** `user_id`, `username`, `display_name`, `avatar_url`, `clip_count`, `star_category` (`{id, name}` o
  `null`), `star_clip` (`{id, title, thumbnail_url}` o `null`, solo si ahora es público) y `last_clip_at`.
- **Nombres:** el perfil guarda una copia del nombre de usuario y del visible, que se refresca en cada recuento y en la
  reconstrucción nocturna. Con ella se ordena y se busca en SQL. Tras un cambio de nombre, el orden y la búsqueda pueden
  ir atrasados hasta esa noche; el nombre que se muestra se lee al momento de `accounts`.
- **Avatar:** `avatar_url` apunta a una ruta nueva, `GET /clippers/{user_id}/avatar`, sin sesión. Sirve el avatar solo
  mientras ese usuario es un clipeador visible; si no, 404. Sin avatar, `avatar_url` es `null`. Los avatares de los
  demás usuarios siguen privados.

Al abrir la fase B (2026-11-29):

- **Dónde vive la ruta:** `GET /carousel` está en las rutas de `videos`, que pinta cada clip como en `/videos`. Pide
  los ids del día a `discovery` desde `videos/wiring.py`. `discovery` guarda la selección, Redis y la tarea diaria. Así
  no hace falta una excepción de import nueva, aunque `videos` pasa a depender de `discovery` en su `wiring.py`.
- **Sin Redis:** la selección sale de un generador con la fecha local como semilla, así que es la misma todo el día. Se
  calcula en cada petición y se avisa en el log. La decisión 37 dice «sin semilla» para la elección normal; esto es
  solo el plan B.
- **`discovery.carousel.selected`:** solo lo emite la tarea diaria, no un recálculo a mitad de día, así que Discord
  recibe un mensaje al día.
- **Respuesta:** `{date, items}`. `date` es el día local de la selección (`AAAA-MM-DD`) e `items`, hasta 5 clips como
  en `/videos`, en el orden elegido. Sin paginación.

Al abrir la fase C (2026-11-29):

- **Página del clip en el frontend:** un ajuste nuevo en Configuración › Discord, «Página de un clip en el frontend»,
  con `{id}` (p. ej. `https://front.example/clips/{id}`). Vacío: `/share` enseña la tarjeta y un enlace al clip, sin
  redirigir. La ruta real hay que confirmarla con el equipo del frontend.
- **Vídeo de la tarjeta:** una ruta propia, `/share/{id}/video.mp4`, solo para anónimos que pueden ver e insertar el clip
  (variante H.264, `inline`). `/clip/{id}` no cambia. La imagen sale de `/share/{id}/thumbnail.jpg`, con la misma
  comprobación.
- **Un aviso por clip (B-046):** tabla `notification_deliveries` de `notifications` (tipo, clip o día, estado
  enviado/fallido/omitido y motivo, fecha), con una clave única por tipo y clip. Servirá también para B-048.
  Reprocesar un clip no lo vuelve a anunciar.
- **Nombre de la orden:** pasa de `media.discord.notify` a `notifications.discord.clip_ready`. Una orden con el nombre
  viejo enviada durante el despliegue no tiene manejador y su flujo muere: como mucho se pierde un aviso. Se avisa a
  devops.
- **Mensajes:** clip nuevo, «<usuario> ha subido un clip» y su enlace `/share`; carrusel, «Carrusel del <fecha>» y un
  enlace `/share` por línea. Sin menciones (`allowed_mentions` vacío, como hoy).

## Contra qué corre

- Decisiones 2 y 4 (propiedad de las tablas; `clippers`, `discovery` y `notifications` son proyecciones de las que nadie
  depende), 21 (tareas programadas), 24 y 26 (Redis es volátil y la aplicación sigue sin él), 27 (ACL), 32 (ajustes),
  35 (clipeadores), 37 (carrusel) y 43 (Discord).
- `lint-imports`: los módulos nuevos solo usan los `public.py` de los demás. Las excepciones de B-086 no crecen.
- El contrato que consume el frontend se diseña aquí y se avisa en [release-v2.md](../../notes/release-v2.md).
- La API no habla con NATS: solo escribe en el outbox (decisión 5).

## Lo que se encontró

- **Eventos:** `videos.clip.created` y `videos.clip.deleted` ya se emiten; `videos.clip.updated` está en el catálogo
  pero «por definir» y no se emite. [events.md](../../notes/events.md) ya prevé `clippers` como consumidor de los tres.
- **Discord hoy:** `NotifyClipReadyHandler` (`media/application/notify_clip_ready.py`) es el segundo paso del flujo
  `media.clip.processing` y ya exige `can(None, embed)`. El notificador vive en
  `media/infrastructure/discord_webhook.py` (B-102) y manda un enlace al frontend, sin tarjeta propia.
- **ACL:** `access` tiene la acción `embed` (decisión 43), `can(actor, action, clip)` y `view_filter(actor)`, que se
  traduce a SQL en los listados. `access` ya usa Redis para su caché de decisiones (`decision_cache.py`), con un plan B
  si Redis falla.
- **Planificador:** `next_run_after(cron, after, timezone)` ya lee el cron en la zona de Configuración › Orquestación,
  incluidos los cambios de hora.
- **Entrega de ficheros:** con `FileResponse`, sin `X-Accel-Redirect` (B-040).

## Fase A: clipeadores

- [x] Módulo `app/modules/clippers` con sus capas, `public.py`, `AGENTS.md` y contrato en `.importlinter`.
- [x] Tabla `clipper_profiles` (usuario, número de clips públicos, categoría estrella, clip estrella elegido, visible) y
  la cuenta por categoría que la mantiene, con su migración y `downgrade`.
- [x] `videos` emite `videos.clip.updated` al editar un clip (cambian categorías o título); `access` emite
  `access.rules.changed` al crear o borrar una regla.
- [x] Recuento de un dueño (`jobs.clippers.profile.refresh`): al quedar listo un clip, al editarlo y al borrarlo.
- [x] Reconstrucción entera (`jobs.clippers.profiles.rebuild`) con `access.rules.changed`, una a la vez.
- [x] Rutas: `GET /clippers` (paginado), `GET /clippers/{user_id}` y `PUT`/`DELETE /me/clipper/star-clip`. Los clips
  de un clipeador siguen siendo `GET /videos?owner_id=`.
- [x] Empate de categoría (gana la del clip más reciente), perfil oculto sin clips y clip estrella borrado
  (decisión 35).
- [x] Tests: dominio del recuento, casos de uso con fakes, repositorio contra SQLite y MySQL, HTTP y los flujos.
- [x] Notas: `api.md`, `events.md`, `release-v2.md` y el `AGENTS.md` del módulo.

## Fase B: carrusel

- [x] Módulo `app/modules/discovery`, con `public.py`, `AGENTS.md` y contrato en `.importlinter`.
- [x] Tarea programada `discovery.carousel.daily` (cron `0 0 * * *`) y su trabajo, que elige hasta 5 clips públicos al
  azar y los guarda en Redis con la fecha local como clave.
- [x] El valor por defecto de la zona del planificador pasa a Europe/Madrid; se corrige lo que hablaba de «UTC».
- [x] `GET /carousel`: lee la caché; si no está, recalcula (decisión 37) y filtra los que ya no son públicos.
- [x] Emite `discovery.carousel.selected` con los ids, para el aviso de Discord de la fase C.
- [x] Tests: selección con menos de 5 y con 0, caché perdida, filtro al leer, cambio de día en la zona, HTTP.
- [x] Notas: `api.md`, `events.md`, `release-v2.md`, README (zona por defecto) y el `AGENTS.md` del módulo.

## Fase C: Discord

- [x] Módulo `app/modules/notifications`; el notificador y `DiscordSettings` salen de `media` (misma `section_key`).
  Cierra B-102.
- [x] `GET /share/{id}`: HTML mínimo con `og:title`, `og:image` y `og:video` (mp4 directo) que redirige a la página del
  clip en el frontend. Un clip que un anónimo no puede ver e insertar da una tarjeta genérica, «Clip privado», sin
  título.
- [x] La ruta pública del mp4 para `og:video`, con la misma comprobación.
- [x] Comando de prueba (`app discord-probe <clip>`), que publica un `/share` en el webhook configurado.
- [x] **Prueba real** por el usuario (2026-11-29), con webhooks reales y sin dominio público: Discord recibe el
  mensaje, pero solo muestra el enlace, porque sus servidores no pueden abrir una URL `localhost`. Webhook comprobado;
  la tarjeta con vídeo en Discord queda para cuando haya entorno de desarrollo con dominio (B-137).
- [x] Aviso de clip nuevo con el enlace `/share`, una sola vez por clip (B-046): se guarda qué clip se anunció.
- [x] Webhook del carrusel y su aviso con `discovery.carousel.selected`.
- [x] Tests: el HTML y sus etiquetas sin filtrar el título de un clip privado, la ruta del mp4, el aviso una sola vez,
  el aviso del carrusel, un fallo de Discord que no cambia nada.
- [x] Notas: `api.md`, `events.md`, `release-v2.md`, `AGENTS.md` de `notifications` y `media`.

## Cómo se verá

- **Fase A:** en el stack de desarrollo, con un usuario de prueba y clips de 1 s: el perfil aparece al quedar listo un
  clip, cuenta solo los públicos, cambia al ocultar uno con una regla de la ACL y se oculta al borrar el último. Datos de
  prueba borrados al terminar.
- **Fase B:** en el stack, la tarea lanzada a mano deja la selección en Redis; `GET /carousel` responde sin sesión,
  recalcula tras borrar la clave y quita un clip ocultado.
- **Fase C:** `/share/{id}` comprobado con `curl` en el stack (etiquetas y tarjeta genérica). La reproducción en Discord
  solo la puede ver el usuario, con su canal de prueba y una URL pública: es la prueba real.

## Preguntas abiertas

- Ninguna ahora. Lo que salga de la prueba real de Discord se pregunta al conocer sus resultados.

## Fuera de este plan

- `X-Accel-Redirect` y la configuración de Nginx (B-040, devops).
- Popularidad y otros criterios del carrusel (decisión 4, «más adelante»).
- Avisar de un clip que se hace público después de procesarse.
- Otros canales de aviso (SMTP) de `notifications`.
- La pantalla del backoffice para el estado de cada aviso de Discord (B-048).

## Cómo quedó

- **Fase A, clipeadores (B-073):**
  - La tabla guarda el resultado del recuento (número, categoría estrella, último clip y clip estrella), no una cuenta
    por categoría: cada recuento parte de cero con lo que `videos` y la ACL dicen ahora, así que repetir una orden da
    lo mismo.
  - El paso `refresh_clipper` va el último del flujo de procesado, después del aviso a Discord: el motor busca los
    pasos por su posición, y un flujo que ya corría al desplegar conserva los suyos. Si el aviso a Discord muere, el
    perfil espera a la reconstrucción de la noche.
  - Una regla de un solo clip recuenta solo a su dueño (flujo `clippers.profile.refresh`); las demás, a todos.
  - La tabla nace vacía: la llena la reconstrucción de esa noche o «Ejecutar ahora» en el backoffice.
- **Fase B, carrusel (B-078):**
  - `discovery` no tiene rutas: `GET /carousel` está en `videos` (respuesta a mitad de trabajo). Cada clip pasa además
    por `GetVideo`, así que una regla que oculta un clip a ese usuario también lo quita de su carrusel.
  - La primera selección guardada del día gana (`SET NX`): la tarea de medianoche anuncia la que ya eligiera una
    petición, en vez de elegir otra.
  - Sin migración: la zona por defecto es un ajuste y la selección vive en Redis.
- **Fase C, Discord (B-079, B-102, B-046):**
  - `notifications` lee los clips con el puerto `ShareableClips`: `ready` y `can(None, embed)`. La tarjeta y sus dos
    ficheros usan la misma comprobación.
  - Una fila por aviso en `notification_deliveries`, también los omitidos con su motivo, así que activar los avisos más
    tarde no anuncia clips anteriores.
  - `discord-probe` no escribe ninguna fila y no necesita «Activado».
  - Comprobado en el stack: etiquetas, mp4 por rangos (206), tarjeta genérica, un solo aviso, la cadena del carrusel por
    el worker real y la migración de ida y vuelta.

## Al terminar

La MR de la última fase pasa las conclusiones a las notas, mueve este fichero a `docs/plans/archive/` y deja el estado
en `HECHO`.
