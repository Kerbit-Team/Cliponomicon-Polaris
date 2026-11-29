# Clipeadores, carrusel y Discord

**Estado:** SIN EMPEZAR
**Backlog:** B-073, B-078, B-079, B-102, B-046 · **Requisitos:** RF-05, RNF-07, RNF-09 · **Conduce:** SrSpooderman

| Fase | Se ocupa de | Necesita | Estado |
|---|---|---|---|
| A | Clipeadores: módulo `clippers`, proyección, rutas y reconstrucción al cambiar la ACL | — | `PENDIENTE` |
| B | Carrusel: módulo `discovery`, tarea diaria, caché en Redis y `GET /carousel` | — | `PENDIENTE` |
| C | Discord: módulo `notifications`, `GET /share/{id}`, prueba real y avisos | B (aviso del carrusel) | `PENDIENTE` |

## El encargo

> «mergeada, vamos con clipeadores, carrusel y Discord» (SrSpooderman, 2026-11-29), tras cerrar el plan de vistos,
> comentarios y miniatura. Es el siguiente paso de la fase 2 de [2026-11-24-fases-v2.md](2026-11-24-fases-v2.md).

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

## Contra qué corre

- Decisiones 2 y 4 (propiedad de las tablas; `clippers`, `discovery` y `notifications` son proyecciones de las que nadie
  depende), 21 (tareas programadas), 24 y 26 (Redis es volátil y la aplicación sigue sin él), 27 (ACL), 32 (ajustes),
  35 (clipeadores), 37 (carrusel) y 43 (Discord).
- `lint-imports`: los módulos nuevos solo usan los `public.py` de los demás. Las excepciones de B-086 no crecen.
- El contrato que consume el frontend se diseña aquí y se avisa en [release-v2.md](../notes/release-v2.md).
- La API no habla con NATS: solo escribe en el outbox (decisión 5).

## Lo que se encontró

- **Eventos:** `videos.clip.created` y `videos.clip.deleted` ya se emiten; `videos.clip.updated` está en el catálogo
  pero «por definir» y no se emite. [events.md](../notes/events.md) ya prevé `clippers` como consumidor de los tres.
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

- [ ] Módulo `app/modules/clippers` con sus capas, `public.py`, `AGENTS.md` y contrato en `.importlinter`.
- [ ] Tabla `clipper_profiles` (usuario, número de clips públicos, categoría estrella, clip estrella elegido, visible) y
  la cuenta por categoría que la mantiene, con su migración y `downgrade`.
- [ ] `videos` emite `videos.clip.updated` al editar un clip (cambian categorías o título); `access` emite
  `access.rules.changed` al crear o borrar una regla.
- [ ] Recuento de un dueño (`jobs.clippers.profile.refresh`): al quedar listo un clip, al editarlo y al borrarlo.
- [ ] Reconstrucción entera (`jobs.clippers.profiles.rebuild`) con `access.rules.changed`, una a la vez.
- [ ] Rutas: `GET /clippers` (paginado), `GET /clippers/{user_id}` y `PUT`/`DELETE /me/clipper/star-clip`. Los clips
  de un clipeador siguen siendo `GET /videos?owner_id=`.
- [ ] Empate de categoría (gana la del clip más reciente), perfil oculto sin clips y clip estrella borrado
  (decisión 35).
- [ ] Tests: dominio del recuento, casos de uso con fakes, repositorio contra SQLite y MySQL, HTTP y los flujos.
- [ ] Notas: `api.md`, `events.md`, `release-v2.md` y el `AGENTS.md` del módulo.

## Fase B: carrusel

- [ ] Módulo `app/modules/discovery`, con `public.py`, `AGENTS.md` y contrato en `.importlinter`.
- [ ] Tarea programada `discovery.carousel.daily` (cron `0 0 * * *`) y su trabajo, que elige hasta 5 clips públicos al
  azar y los guarda en Redis con la fecha local como clave.
- [ ] El valor por defecto de la zona del planificador pasa a Europe/Madrid; se corrige lo que hablaba de «UTC».
- [ ] `GET /carousel`: lee la caché; si no está, recalcula (decisión 37) y filtra los que ya no son públicos.
- [ ] Emite `discovery.carousel.selected` con los ids, para el aviso de Discord de la fase C.
- [ ] Tests: selección con menos de 5 y con 0, caché perdida, filtro al leer, cambio de día en la zona, HTTP.
- [ ] Notas: `api.md`, `events.md`, `release-v2.md`, README (zona por defecto) y el `AGENTS.md` del módulo.

## Fase C: Discord

- [ ] Módulo `app/modules/notifications`; el notificador y `DiscordSettings` salen de `media` (misma `section_key`).
  Cierra B-102.
- [ ] `GET /share/{id}`: HTML mínimo con `og:title`, `og:image` y `og:video` (mp4 directo) que redirige a la página del
  clip en el frontend. Un clip que un anónimo no puede ver e insertar da una tarjeta genérica, «Clip privado», sin
  título.
- [ ] La ruta pública del mp4 para `og:video`, con la misma comprobación.
- [ ] Comando de prueba (`app discord-probe <clip>`), que publica un `/share` en el webhook configurado.
- [ ] **Prueba real** por el usuario; sus resultados se anotan aquí antes de seguir.
- [ ] Aviso de clip nuevo con el enlace `/share`, una sola vez por clip (B-046): se guarda qué clip se anunció.
- [ ] Webhook del carrusel y su aviso con `discovery.carousel.selected`.
- [ ] Tests: el HTML y sus etiquetas sin filtrar el título de un clip privado, la ruta del mp4, el aviso una sola vez,
  el aviso del carrusel, un fallo de Discord que no cambia nada.
- [ ] Notas: `api.md`, `events.md`, `release-v2.md`, `AGENTS.md` de `notifications` y `media`.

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

Se rellena al terminar cada fase.

## Al terminar

La MR de la última fase pasa las conclusiones a las notas, mueve este fichero a `docs/plans/archive/` y deja el estado
en `HECHO`.
