# Backlog

La cola priorizada de trabajo del backend: mejoras, deudas, bugs y requisitos de V2. Sustituye al
antiguo `TODO.md`. Lo que una sesión encuentra mal fuera de su tarea no entra aquí directamente: va
a [findings/](findings/README.md), y el usuario decide si pasa a la cola.

## Reglas

- Cada elemento tiene un id estable `B-NNN`, que no se reutiliza aunque el elemento se descarte.
- Formato: `- [ ] B-NNN [ÁREA] título: descripción.`
  - Áreas: `API`, `AUTH`, `WORKER`, `BACKOFFICE`, `LOGGING`, `INFRA`, `SEC`, `TESTS`, `DOCS`.
  - Los elementos de Cliponomicon V2 llevan además `[V2 RF-NN]` o `[V2 RNF-NN]`, con el id del documento de requisitos de V2.
    Este repositorio solo cubre el backend; aquí se apunta únicamente la parte de backend de cada requisito.
- Los elementos se planifican con el usuario antes de trabajarlos ([questions.md](../rules/questions.md)); el trabajo que no
  cabe en una sesión lleva su plan en [docs/plans/](../plans/), que cita el `B-NNN`.
- Las mejoras de Mateu Python llevan `[MATEU]` ([backoffice.md](../rules/backoffice.md)).
- Al terminarlo se marca `[x]` y se deja aquí hasta la siguiente limpieza. Los descartados se marcan `[-]` con el motivo;
  los sustituidos por V2, `[-] … Sustituido por B-NNN`.
- Las ideas nuevas se añaden al final de su prioridad con el siguiente id libre.

Siguiente id libre: **B-139**

Requisitos de V2 sin trabajo de backend o sin definir, que no se apuntan aquí: RF-01 (SSO, ya hecho),
RF-07 (server meshing, de momento solo una idea), RF-10 (página del clip, solo frontend), RNF-05 (OmniPOV, sin definir),
RNF-08 (tamaño de cards, solo frontend).

## Prioridad alta

V2, bases técnicas (las necesitan muchos otros requisitos):

- [x] B-064 [INFRA][V2 RNF-12] Configuración persistida: en base de datos, por componente (clave + payload JSON validado por esquema) y editable desde el backoffice. Migrar flags, URLs y límites seleccionados de las variables de entorno: SSO, SMTP, duración de sesión, máximo de reacciones, webhooks, backups y modo demo. Faltan por definir el esquema exacto, los tipos y la validación.
  - Diseño acordado (decisión 32): secciones Pydantic por módulo con defaults en código, solo cambios en MySQL con historial, y secretos cifrados con `ENCRYPTION_KEY`, de solo escritura en el backoffice.
  - Principio acordado: todo parámetro funcional u operativo se edita desde el backoffice. En el `.env` solo queda lo de arranque y conexión (`DATABASE_URL`, `NATS_URL`, `REDIS_URL`, `SECRET_KEY`, `ENCRYPTION_KEY`).
  - Incluir retenciones y topes de los streams de JetStream.
  - Avance: 1.3a hecho (2026-11-25): módulo `settings`, pantallas de formulario e historial, `ENCRYPTION_KEY` y piloto
    `MAX_VIDEO_REACTIONS_PER_USER` (ya fuera del `.env`). Falta 1.3b: el resto del inventario. Para eso el formulario tendrá que
    admitir listas (`CORS_ALLOWED_ORIGINS`, `VIDEO_ALLOWED_MIME_TYPES`, dominios OIDC); hoy solo `int`, `float`, `bool`, `str` y secretos.
    CORS se aplica en un middleware al arrancar: pasarlo al backoffice exige leerlo en cada petición.
  - Hecho 1.3b (2026-11-25): todo el inventario «pasa al backoffice», en 9 secciones. Mínimo y máximo opcionales de tamaño
    y duración (decisión del usuario). CORS con middleware propio. Constantes: `APP_NAME`, `APP_VERSION`, `JWT_ALGORITHM`,
    `VIDEO_PROCESSING_QUEUE_NAME`; `APP_DEBUG` borrado. `BACKOFFICE_API_BASE_URL` se quedó para el build del backoffice viejo y se fue con él
    (2026-11-25). SMTP, backups, modo demo y JetStream declararán su sección cuando existan (principio de arriba).
  - Cerrado en el repaso del 2026-12-09: backups («Copias de seguridad») y JetStream («Mensajería») ya tienen su sección;
    SMTP y el modo demo la declararán cuando existan, como cualquier módulo nuevo.
  - Inventario de variables actuales (`config/settings.py`), para el aviso del changelog. Clasificación propuesta, a revisar al implementar:
    - Se quedan en el `.env` (arranque, conexión, despliegue):
      - `DATABASE_URL`, `REDIS_URL`, `NATS_URL` (nueva), `SECRET_KEY`, `ENCRYPTION_KEY` (nueva);
      - `VIDEO_STORAGE_PATH`, `APP_ROOT_PATH`, `APP_ENV`, `LOG_LEVEL`, `LOG_FORMAT`.
    - Pasan al backoffice:
      - `ACCESS_TOKEN_EXPIRE_MINUTES`, `REFRESH_TOKEN_EXPIRE_DAYS`;
      - `CORS_ALLOWED_ORIGINS`;
      - `OIDC_*`, con `OIDC_CLIENT_SECRET` cifrado;
      - `STEAM_WEB_API_KEY`, `STEAM_WEB_API_BASE_URL`, `STEAMGRIDDB_API_KEY`, `STEAMGRIDDB_API_BASE_URL` (claves cifradas);
      - `MAX_VIDEO_SIZE_BYTES`, `MAX_VIDEO_DURATION_SECONDS`, `MAX_VIDEO_TAGS`, `MAX_VIDEO_REACTIONS_PER_USER`, `VIDEO_ALLOWED_MIME_TYPES`;
      - `VIDEO_PROCESSING_MAX_ATTEMPTS`, `VIDEO_PROCESSING_JOB_TIMEOUT_SECONDS`;
      - `BACKOFFICE_API_BASE_URL`, `PUBLIC_CLIP_BASE_URL`, `DISCORD_WEBHOOK_ENABLED`, `DISCORD_WEBHOOK_URL` (URL cifrada).
    - Desaparecen:
      - `SUPER_ADMIN_USERNAME`, `SUPER_ADMIN_PASSWORD` (decisión 31; ya quitadas en el paso 1.1);
      - `VIDEO_PROCESSING_QUEUE_NAME` (RQ);
      - `APP_NAME`, `APP_VERSION`, `JWT_ALGORITHM`, que pasan a ser constantes del código;
      - `APP_DEBUG`, que se revisa al implementar.
- [x] B-065 [AUTH][V2 RNF-12] Primer superusuario por comando de consola: usuario y contraseña introducidos en la terminal al poner en marcha la instancia. Quitar `SUPER_ADMIN_USERNAME`/`SUPER_ADMIN_PASSWORD` del `.env` y del arranque automático. Diseño acordado (decisión 31):
  - `app create-superuser`, interactivo o con `--username` y `--password-stdin`;
  - `app reset-password <usuario>`, que revoca las sesiones (desde el 1.9a);
  - sin superusuario, la aplicación arranca y avisa.
- [x] B-066 [WORKER][V2 RF-08/RNF-07] Worker con varios tipos de trabajo:
  - Scheduler dentro del orquestador (B-093), con programación cron editable en el backoffice y opción por tarea de «lanzar al iniciar» o «saltar» si se perdió la hora (decisión 21).
    - Hecho 1.6c (2026-11-26): scheduler, tabla `schedules`, zona horaria y purga diaria de flujos. Hecho 1.6d (2026-11-27): edición y «Lanzar ahora» en el backoffice.
  - Tipos de trabajo (procesar vídeo, backup, carrusel diario) declarados por cada módulo en su `public.py`, sin enum central (decisión 17). Se transportan por JetStream (B-089).
    - Hecho: cada módulo declara sus órdenes y sus `JOB_ROUTES` en su `wiring.py`, que reúne `app/bootstrap/messaging.py`.
  - Permitir N workers: quitar el `container_name` fijo de los compose.
    - Hecho: el servicio `supervisor` ya no tiene `container_name` ni puerto. Comprobado el 2026-12-09 con dos en el stack
      de desarrollo: seis trabajos repartidos tres y tres, relay y orquestador activos en uno solo, y al parar ese, el otro
      tomó los dos en 5 s.
  - Ampliable a nuevos tipos: sin enum central; el versionado es el de los eventos (decisión 17).
- [x] B-067 [AUTH][V2 RNF-10/RNF-01] Sesiones revocables y «Recuérdame»:
  - Diseño acordado (decisión 25): sesiones en MySQL (`accounts`), refresh token con id de sesión y rotación con detección de reutilización, access token corto sin estado, listado y cierre de sesiones por usuario.
  - Refresh tokens persistidos con rotación y revocación por usuario, más logout.
  - Duración configurable desde el backoffice (B-064); la de referencia es unos 7 días.
  - Distinguir sesiones con y sin «Recuérdame»; el comportamiento sin la opción y la política de almacenamiento están pendientes.
  - Lo necesita RNF-01 para revocar las sesiones de las cuentas fusionadas.
  - «Recuérdame» y entrega de tokens (decisión 30):
    - duraciones configurables;
    - refresh token en cookie `httpOnly` por defecto, con modo `body` opcional para dominios distintos;
    - access token en memoria.
  - Al crear las sesiones, que `app reset-password` (paso 1.1) revoque todas las del usuario (decisión 31).
  - Hecho 1.9a (2026-11-28): tabla `auth_sessions`, refresh token opaco con rotación y detección de reutilización, «Recuérdame», modo `cookie`/`body`, `POST /auth/logout` y `reset-password` que revoca. Hecho 1.9c (2026-11-28): listado y cierre (API y pantalla «Sesiones»), sesión del backoffice con «Recuérdame» y purga diaria.
  - El backoffice (paso 1.2) guarda en su cookie el token de acceso, que caduca a los 15 minutos. Pasarlo a la sesión con renovación.
- [x] B-068 [SEC][V2 RF-03] ACL:
  - Reglas en base de datos por usuario, con alcance de instancia, categoría, tag y clip.
  - Precedencia: la regla de clip gana a la de categoría o tag; entre categoría y tag gana el bloqueo; sin reglas, el clip es público.
  - El propietario configura las de sus clips; el admin, las de instancia, categoría y tag.
  - Aplicarlas en listados, detalle, ficheros (`/stream`, `/clip`, `/download`, `/thumbnail`) e interacciones.
  - Migrar `is_registered_only`.
  - Tablas, precedencia y contratos: plan [2026-11-28-acl.md](../plans/archive/2026-11-28-acl.md) (2026-11-28).
  - Hecha la fase A (2026-11-28): módulo `access` con la tabla y la precedencia, sin consumidores aún.
  - Hecha la fase B (2026-11-29): la ACL decide en listados, detalle, ficheros, interacciones, Discord y subida; `is_registered_only` migrado y retirado.
  - Hecha la fase C (2026-11-29): rutas `/videos/{id}/access-rules`, pantalla «Reglas de acceso» y reglas del clip en el detalle de «Vídeos».
  - Hecha la fase D (2026-11-29): caché de decisiones en Redis con plan B en MySQL. B-068 terminada.
- [x] B-069 [API][V2 RF-12] Enlaces temporales:
  - Tabla con código, clip, usuario que concede, ACL propia y caducidad.
  - La ACL del enlace prevalece sobre la del clip: puede permitir acceso anónimo o exigir registro.
  - El creador puede listar y revocar sus enlaces.
  - Código aleatorio corto (~22 caracteres) y validación también en las peticiones de ficheros (decisión 28).
  - Depende de B-068.
  - Plan [2026-11-29-enlaces-temporales.md](../plans/archive/2026-11-29-enlaces-temporales.md) (2026-11-29).
  - Hecha la fase A (2026-11-29): tabla y gestión de los enlaces por la API.
  - Hecha la fase B (2026-11-29): rutas `/links/{code}` para abrir el clip, sus ficheros, reacciones y favorito.
  - Hecha la fase C (2026-11-29): pantalla «Enlaces temporales» y purga nocturna. B-069 terminada.

Arquitectura (acordado el 2026-11-16: monolito modular orientado a eventos, con la opción de desacoplar módulos en el futuro;
el proyecto también sirve para aprender y enseñar arquitectura):

- [x] B-086 [INFRA] Límites del monolito modular. **Primera prioridad: activar import-linter con la lista de excepciones actual; después, ir arreglando.**
  - Cada módulo expone `public.py`; desde fuera solo se importa eso. La comunicación asíncrona va por eventos.
  - `Actor` común en `shared` y dependencia única `get_current_actor`, implementada por `auth` detrás de un puerto.
  - Fusionar `auth` y `users` en `accounts` (elimina el ciclo `auth ↔ users`), y mover el storage y el transcoder de `shared` al nuevo módulo `media`.
  - Reorganizar según el mapa de módulos de V2 (`docs/notes/decisions.md` › Ya decididas › (4)): sacar `media`, `catalog` e `interactions` de `videos`, y crear los módulos nuevos a medida que se aborde cada requisito.
  - Propiedad estricta de tablas: sin joins ni SQL entre tablas de módulos distintos; los datos ajenos se piden a `public.py` o se replican con eventos.
  - Detalle en `docs/notes/decisions.md` › Ya decididas.
  - ✅ Linter activado el 2026-11-24 (paso 0.2):
    - 9 normas y 72 excepciones en `.importlinter`;
    - se añadieron los `__init__.py` que faltaban en `app/`;
    - las capas quedaron `entrypoints` → `wiring` → `infrastructure` → `application` → `domain`, más una norma aparte para que `entrypoints` no use `infrastructure`.
    - ✅ 0.3 (2026-11-24): `auth` + `users` → `accounts`; ciclo eliminado; excepciones de 72 a 58.
    - ✅ 0.4 (2026-11-24):
      - se separan `catalog` (categorías y tags) e `interactions` (favoritos y reacciones) de `videos`;
      - las tablas de asignación clip↔categoría/tag se quedan en `videos`;
      - excepciones de 58 a 79, por las 21 dependencias destapadas, marcadas `B-086 0.4`.
    - ✅ 0.5 (2026-11-24):
      - nuevo módulo `media`: almacenamiento, FFmpeg, cola, procesado, aviso a Discord y rutas de ficheros;
      - `shared` ya no depende de ningún módulo (sus 6 excepciones desaparecen);
      - excepciones de 79 a 96, por las 34 dependencias destapadas, marcadas `B-086 0.5`.
    - ✅ 0.6 (2026-11-24):
      - `Actor` y `Role` en `shared`; puerto de identidad en `shared/wiring.py`, implementado por `accounts` y conectado en `app.bootstrap`;
      - `videos`, `media`, `catalog` e `interactions` dejan de importar `accounts`;
      - excepciones de 96 a 78 (las 18 que ya no se cumplían, borradas).
    - ✅ 0.7 (2026-11-24): unidad de trabajo; no cambia los límites entre módulos (siguen 78 excepciones).
    - Siguiente reducción: fase 1, con los `public.py` y los eventos.
    - Repaso del 2026-12-09: quedan 42 excepciones en `.importlinter` (eran 78 tras el 0.7).
    - `videos` ↔ `interactions`: plan [2026-12-15-limites-videos-interactions.md](../plans/archive/2026-12-15-limites-videos-interactions.md).
      Hecho el 2026-12-15: cada uno usa solo el `public.py` del otro; quedan 25 excepciones.
    - `videos` ↔ `media`: plan [2026-12-15-limites-videos-media.md](../plans/archive/2026-12-15-limites-videos-media.md).
      Hecho el 2026-12-15; quedan 7 excepciones: `videos` → `catalog` (4), `videos` → `accounts` (B-104), `catalog` → `steam` y
      `jwt_service` dentro de `accounts`.
    - Las siete últimas: plan [2026-12-15-limites-restantes.md](../plans/archive/2026-12-15-limites-restantes.md).
      Hecho el 2026-12-15: `.importlinter` queda sin excepciones.
  - Pasos para activar el linter (aprobados para hacerse de los primeros):
    1. Añadir `import-linter` a `requirements/dev.txt`.
    2. Crear `.importlinter` con estas reglas:
       - módulos aislados entre sí, salvo su `public.py`;
       - `shared` no importa módulos;
       - capas por módulo (`entrypoints` → `application` → `domain`; `infrastructure` implementa los puertos de `domain`);
       - `domain` sin FastAPI ni SQLAlchemy;
       - `app/bootstrap` y los `wiring.py` como excepciones permanentes, porque son los que montan las piezas;
       - `app/workers` como consumidor externo, que solo puede usar `public.py`.
       Comprobar antes la sintaxis exacta en la documentación de import-linter.
    3. Recoger lo que hoy incumple como excepciones con comentario `# B-086`: ciclo `auth ↔ users`, `admin` y el worker usando la infraestructura de otros módulos, `shared → videos` y `videos → steam/wiring`.
    4. Documentar `lint-imports` y cómo funcionan las excepciones en `AGENTS.md` y `docs/rules/code.md`.
    5. Verificar: `lint-imports` pasa; un import prohibido nuevo hace que falle (probarlo y deshacerlo); los tests siguen en verde. No se cambia código de la aplicación.
  - Hacerlas cumplir con **import-linter**. El contrato vive en el repo y se ejecuta en local con `lint-imports`; devops lo integra en Jenkins.
  - Documentarlas en `docs/notes/architecture.md`.
  - Revisar las dependencias cruzadas actuales: `admin` usa la infraestructura de `videos` y `users`, y `videos` usa `steam/wiring`.
- [x] B-087 [INFRA] Bus de eventos con outbox transaccional:
  - Hecho 1.5a (2026-11-26): eventos y sobre CloudEvents en `shared`, unidad de trabajo que escribe el outbox, tablas `outbox` y `processed_messages`, eventos `videos.clip.created` y `videos.clip.deleted`. Hecho 1.5b (2026-11-26): NATS JetStream en el compose de desarrollo, puerto `EventBus`, adaptador y doble. Hecho 1.5c (2026-11-26): relay con candado, aviso tras el commit, revisión periódica, purga y sección «Mensajería». Falta: consumidores reales (auditoría, `worker_events`, notificaciones; 1.6 y 1.8) y las órdenes de trabajo por el outbox (1.8).
  - Incluye la unidad de trabajo: los repositorios dejan de hacer `commit` por su cuenta y las entidades registran sus eventos, que la unidad de trabajo pasa al outbox al confirmar (decisión 12).
  - Puerto `EventBus` con adaptador intercambiable.
  - Envelope común: id, tipo, versión, `occurred_at`, `correlation_id` y payload.
  - Catálogo de eventos versionado.
  - Tabla outbox escrita en la misma transacción que el cambio, más un relay que publica en el broker.
  - Consumidores idempotentes.
  - Pasan a ser consumidores: auditoría, `worker_events` y notificaciones.
    - Repaso del 2026-12-09: las notificaciones son pasos de flujos del orquestador y las órdenes de trabajo van por el
      outbox (1.6 y 1.8). Retirar `worker_events` es B-134. La auditoría se queda en la transacción del caso de uso
      (decisión del usuario, anotada en la decisión 15).
  - Broker acordado: **NATS JetStream** (ligero, plug and play, sirve para eventos y para colas de trabajo). Redpanda y Kafka se descartaron por consumo de RAM. Un adaptador para Kafka podrá añadirse en el futuro detrás del mismo puerto.
  - El outbox sirve también para las órdenes de trabajo: el job se escribe en la misma transacción que el vídeo. Así se elimina el 503 y el rollback de la subida cuando la cola no está disponible.
- [x] B-096 [INFRA] Soporte de MySQL, MariaDB y PostgreSQL:
  - Hecho el 2026-12-15: plan [2026-12-15-motores-bd.md](../plans/archive/2026-12-15-motores-bd.md). La mudanza entre motores sigue en B-081.
  - Puertos con adaptador por motor: `DatabaseBackupTool` y `DistributedLock`.
  - Migraciones portables y revisión de colaciones, emoji y JSON.
  - Tests de integración en los tres motores; devops lo integra en Jenkins.
  - Mudanza entre motores mediante la exportación neutra de B-081.
  - Detalle en `docs/notes/decisions.md` › Ya decididas › Motores de base de datos soportados.
- [x] B-093 [ARQ] Orquestador central de flujos (cerebro).
  - Hecho 1.6a (2026-11-26): módulo `orchestration`, motor de flujos, reintentos, muertos y proceso con candado. Hecho 1.6b: ejecutor de trabajos y flujo piloto de borrado de ficheros. Hecho 1.6c: scheduler. Hecho 1.6d (2026-11-27): pantallas de flujos, muertos y tareas programadas. El procesado de vídeo en flujos es el 1.8.
  - Coordina todos los flujos entre módulos: escucha eventos y envía órdenes o trabajos.
  - Flujos definidos en código; estado de cada flujo en MySQL.
  - Corre en el rol `worker`, con una sola instancia activa (candado).
  - Vista de control en el backoffice: outbox, streams, trabajos muertos y flujos en curso.
  - Depende de B-087 (outbox y bus). Detalle en `docs/notes/decisions.md` › Ya decididas › Orquestación central.
  - Sustituye a `worker_events`: la actividad del backoffice sale de los flujos y de los eventos `worker.*`. Borrar la tabla cuando la vista nueva funcione (decisión 15).
- [x] B-088 [WORKER] Supervisor de workers con autoescalado:
  - Hecho 1.7a (2026-11-27): `app worker`, cuadrilla de procesos, sustitución de hijos muertos y apagado ordenado. Hecho 1.7b (2026-11-27): escalado por cola y memoria, `max_ack_pending` y eventos `worker.*`. Hecho 1.7c (2026-11-27): tabla `worker_nodes` con latido, sección «Workers» en «Estado» y servicio `supervisor` en el compose de desarrollo.
  - Servicio que consume los trabajos y ajusta el número de instancias de procesamiento según el volumen pendiente.
  - Límites mínimo y máximo, umbrales y CPU, configurables (B-064).
  - Plug and play: sin intervención de devops en la máquina del owner.
  - Puede alojar el scheduler de B-066.
  - Controles contra la saturación acordados: tope automático según núcleos (ajustable), `max_ack_pending`, `nice` y límite de hilos de FFmpeg. Detalle en `docs/notes/decisions.md` › Ya decididas › (7).
  - Reglas de escalado, modelo de procesos y apagado ordenado: `docs/notes/decisions.md` › decisión 20.
  - Escalado acordado: procesos de procesamiento dentro del contenedor del worker, sin socket de Docker. Detrás de un puerto `WorkerScaler`, por si en el futuro se añade otro mecanismo.
- [x] B-090 [BACKOFFICE] Backoffice metadata-driven:
  - Sustituir el router `admin` y el backoffice actual por una SPA genérica que pinta vistas, formularios y acciones a partir de metadatos que expone el backend, al estilo de Mateu.
  - Cada módulo describiría sus propias vistas de administración.
  - Framework: Mateu, construido por el equipo de backend. Es solo para administración, pero incluye también las funciones comunes, para que un admin lo pueda usar y comprobar todo sin el frontend.
  - ~~Empezar con una prueba de concepto del servidor Python de Mateu.~~ Hecho en el paso 1.2 (2026-11-25): base con login, identidad, menú y la vista «Estado de la instancia». Configuración hecha en el 1.3. El backoffice viejo (React) se borró el 2026-11-25 por decisión del usuario; faltan las pantallas de operación (B-117, paso 1.3c).
  - Diseño aparte de la lógica del backend: `docs/notes/backoffice.md`.
  - Afecta a B-014–B-016, B-025, B-029–B-033, B-048 y B-056, que habrá que revisar cuando se diseñe.
  - Cerrado en el repaso del 2026-12-09: el backoffice es Mateu (1.2 y 1.3) con las pantallas de operación (B-117).
    Los elementos que cita siguen abiertos por su cuenta.
- [x] B-089 [WORKER] Retirar RQ cuanto antes:
  - Hecho 1.8a (2026-11-27): el procesado es el flujo `media.clip.processing`. Hecho 1.8b (2026-11-28): fuera jaimito, «Cola», `/admin/queue/*`, el servicio `worker` y `rq`; `app media resume-processing` retoma, desde la base de datos, los clips sin flujo (no lee RQ).
  - Cola de trabajos sobre JetStream detrás de un puerto `JobQueue`: stream en modo work-queue, consumidor durable, redistribución por `ack_wait` si el worker cae, e `in_progress()` para no superar el `ack_wait` en transcodificaciones largas.
  - Deduplicación con `Nats-Msg-Id`, que sustituye al job id `video-processing-{id}`.
  - El estado de los trabajos (intentos, último error, muertos) vive en las tablas de pasos del orquestador (B-093); no hay tabla `jobs` ni stream `DEAD` (decisiones 16, 18 y 19). Los reintentos los decide el orquestador.
  - Corte directo sin compatibilidad con V1 (decisión 22):
    - no se migran trabajos de RQ;
    - se elimina la reconciliación de `pending` al arrancar;
    - el aviso de «terminar procesos y apagar antes de actualizar» lo pone el usuario en el changelog.
  - Sustituir `/admin/queue/*` por la vista de control del orquestador y adaptar los tests.
  - Quitar `rq` de las dependencias.
  - Redis se mantiene como almacenamiento volátil (cachés, progreso, carrusel…) para que los datos efímeros no acaben en MySQL.

Anteriores a V2:

- [-] B-001 [INFRA] CI en GitLab. Fuera del alcance del equipo de backend: la CI/CD la gestiona devops con Jenkins. Backend deja en el repo los comandos y configuraciones (tests, import-linter) para que devops los integre. `.github/` ya está borrado.
- [x] B-002 [SEC] `.env.example` sin datos de red: sustituir la IP local de `OIDC_REDIRECT_URI` y `OIDC_ALLOWED_FRONTEND_DOMAINS` por placeholders `example.com` y dejar `OIDC_ENABLED=false`. Hecho 2026-11-29: ya estaba resuelto desde el 1.3b (sin las líneas de OIDC; `APP_HOST` es una dirección genérica).
- [x] B-003 [SEC] Tokens OIDC fuera de la URL: el callback redirige con `access_token` y `refresh_token` en la query string, que queda en el historial y en los logs del proxy. Decidido (decisión 29): código de un solo uso (1 min) canjeable por POST, guardado en la tabla de sesiones. Depende de B-067. Hecho 1.9b (2026-11-28): `POST /auth/oidc/exchange`.
- [x] B-004 [API] Validación de categorías: comprobar que `category_ids` existen antes de crear o editar vídeos y devolver `422` con los ids inválidos en vez de fallar por FK. Hecho 2026-11-29 (rama de arreglos pequeños): 422 con los ids que no existen, también al editar.
- [ ] B-005 [API] Auditoría de importación SteamGridDB: registrar actor, `steam_appid`, `steamgriddb_game_id`, thumbnails encontrados y resultado.
- [-] B-006 [API] Evento `video.upload.received`. Sustituido por B-087: se define como evento del catálogo, y la correlación va en el `correlation_id` del envelope.
- [-] B-007 [API] Evento `video.processing.enqueued`. Sustituido por B-087: se define como evento del catálogo, y la correlación va en el `correlation_id` del envelope.
- [ ] B-008 [API] Contrato de subida bulk: decidir límite por lote, respuesta parcial o todo-o-nada, idempotencia por lote y errores por índice. Ya existen schemas `BulkVideoUpload*` sin endpoint.
- [x] B-009 [LOGGING] Formato JSON configurable: hecho, `LOG_FORMAT=pretty|json` (verificado el 2026-11-16).
- [-] B-010 [LOGGING] Correlación request → worker. Sustituido por B-087: se define como evento del catálogo, y la correlación va en el `correlation_id` del envelope.
- [-] B-011 [WORKER] Evento `video.processing.started`. Sustituido por B-087: se define como evento del catálogo, y la correlación va en el `correlation_id` del envelope.
- [ ] B-012 [WORKER] Metadatos de FFmpeg/ffprobe en eventos: duration_seconds, width, height, aspect_ratio, variants_count, output_size_bytes.
- [ ] B-013 [WORKER] Tipos de error normalizados: `ffprobe_failed`, `ffmpeg_failed`, `storage_missing`, `repository_error` y `unknown`, para filtrar en el backoffice.
- [ ] B-014 [BACKOFFICE] Timeline en el detalle de vídeo: mostrar en orden subida, encolado, processing.started, completed/failed, retry y delete.
- [-] B-015 [BACKOFFICE] Filtros de eventos del worker: añadir event_type, date_from/date_to, owner_id y request_id a los actuales level/video_id/job_id. Cerrado sin hacer (2026-12-15): la pantalla se retiró con B-134.
- [ ] B-016 [BACKOFFICE] Metadata en auditoría: hacerla expandible en cada entrada, además de actor/action/entity/result.

## Prioridad media

V2, interacciones y funcionalidades con pocas dependencias:

- [x] B-098 [ARQ] Hallazgo de 0.4: el contador `favorite_count` vive en la tabla `videos`, pero lo escribe `interactions` al añadir o quitar un favorito (`SqlAlchemyInteractionRepository`). Corregir cuando exista el bus (B-087): `interactions` emite un evento de favorito y `videos` actualiza su contador. Acordado 2026-12-15: sin evento; `interactions` lo pide a `videos.public` en la misma transacción. Hecho 2026-12-15 (`Clips.change_favorite_counts`).
- [x] B-099 [ARQ] Hallazgo de 0.4: «Mis favoritos» (`GET /interactions/me/video-favorites`) cruza `video_favorites` con `videos` en una sola consulta desde `interactions`. Corregir: `interactions` devuelve los ids y `videos` carga los clips por su `public.py`. Hecho 2026-12-15: la ruta vive en `videos` (`ListFavorites`), con la misma dirección.
- [x] B-100 [ARQ] Hallazgo de 0.4: los listados y el detalle de `videos` consultan favoritos y reacciones de `interactions` por cada clip (N+1). Revisar al definir los `public.py`, con consultas por lote. Hecho 2026-12-15: una lectura por dato para toda la página (puerto `InteractionsOfClips`).
- [x] B-101 [ARQ] Hallazgo de 0.5: el estado de procesado (estado, ancho, alto, relación de aspecto, duración, miniatura) vive en columnas de `videos`, pero lo escribe `media` con `SqlAlchemyMediaProcessingRepository`, que reutiliza `get_video_model` de `videos`. Corregir en la fase 1: tabla propia de `media` y evento `media.processed` para que `videos` actualice su estado. Hecho 2026-12-15 de otra forma, acordada con el usuario: las columnas se quedan en `videos` y `media` las cambia con `ClipProcessing` (`videos.public`), en su misma transacción.
- [x] B-102 [ARQ] Hallazgo de 0.5: el aviso a Discord vive provisionalmente en `media/infrastructure/discord_webhook.py`. Pasarlo al módulo `notifications` cuando exista, reaccionando al evento de clip listo. Hecho 2026-11-29 (plan de clipeadores, carrusel y Discord).
- [ ] B-103 [ARQ] Hallazgo de 0.6: `UserRole` es otro nombre de `Role` (`accounts/domain/user.py`). Renombrar a `Role` en `accounts`, `admin` y tests, y quitar el alias. En el OpenAPI el enum ya se llama `Role`.
- [x] B-104 [ARQ] Hallazgo de 0.6: `videos` carga el nombre del dueño con una relación a `UserModel` (tabla `users` de `accounts`), y el worker importa `UserModel` solo para registrar las tablas. Corregir con la proyección del dueño en `videos` (evento `accounts.user.updated`) o pidiéndolo a `accounts.public`. Hecho 2026-12-15 de la segunda forma: `UserNames` en `accounts.public`, una consulta por respuesta.
- [x] B-105 [ARQ] Hallazgo de 0.7: ante un error de integridad, los repositorios de `accounts` e `interactions` hacen `session.rollback()`, que descarta toda la unidad de trabajo, no solo su escritura. Hoy no importa (cada caso de uso hace una sola escritura), pero al combinar escrituras usar `session.begin_nested()` (SAVEPOINT). Hecho 2026-12-15 en los dos.
- [x] B-140 [ARQ] Los `wiring.py` de `interactions` (autores de comentarios) y `clippers` (nombres, avatares y categorías) leen con su propia consulta las tablas de `accounts` y `catalog`. El linter lo permite, porque un `wiring.py` monta las piezas, pero la decisión (2) pide usar el `public.py` del dueño: `UserNames` y `ReadCatalog` ya lo cubren, salvo los avatares. Visto al cerrar B-086. Hecho 2026-12-15: `UserNames` da también el avatar, y los dos módulos usan las lecturas públicas.
- [x] B-106 [ERROR] Hallazgo de 0.7 (ya existía): subir o editar un clip con un id de tag o categoría que no existe devuelve 500. Validar los ids y responder 400 (o 404) con un mensaje claro. Hecho 2026-11-29 junto con B-004: 422, no 400 ni 404 (respuesta del usuario).
- [x] B-107 [ARQ] Hallazgo de 0.7: la idempotencia y la auditoría de `admin` hacen `commit` sobre la misma sesión de la petición, así que también guardan lo que el caso de uso tenga pendiente. Darles su propia sesión cuando se rehagan (la auditoría desaparece con `admin`, 1.10). Hecho 2026-12-15: la idempotencia usa una sesión propia; la auditoría ya se guarda con su cambio desde que se retiró `admin`.
- [ ] B-108 [MEJORA] Pendiente de la fase 0: en `videos`, `media`, `catalog` e `interactions` las variables siguen llamándose `current_user` aunque ahora son un `Actor`. Renombrarlas a `current_actor` (cosmético, sin cambio de contrato).
- [ ] B-109 [TESTS] Pendiente de la fase 0: los tests de `catalog`, `interactions` y `media` siguen en `tests/videos/`, `tests/http/` y `tests/shared/`. Repartirlos en carpetas por módulo, como `tests/accounts/`.
- [ ] B-110 [BACKOFFICE] Login del backoffice con OIDC: hoy `/backoffice/login` solo admite cuentas locales. Reutilizar el flujo de `/auth/oidc` para que acabe dejando la cookie del backoffice.
- [ ] B-111 [HALLAZGO][MATEU][BACKOFFICE] Backoffice detrás de un prefijo: Mateu sirve sus ficheros en `/assets` y la subida en `/mateu/v3/upload`, en la raíz. Con `APP_ROOT_PATH` o un proxy que añada prefijo (p. ej. `/api` en el dominio del backoffice viejo) habría que probar `public_base_path`/`forwarded_prefix_trusted` de `add_mateu`. En el dominio de la API (`/` → api) funciona.
- [x] B-112 [HALLAZGO][CALIDAD] `ruff` marca como sin usar `UserModel` en `admin/infrastructure/read_model.py` y `VideoProcessingErrorModel` en `app/workers/video_processing.py`. Puede que estén para registrar modelos en SQLAlchemy (relaciones por nombre): comprobarlo antes de quitarlos, o dejarlos con `# noqa: F401` y el motivo. ✅ (2026-11-26, 1.5d) `read_model.py`: import quitado. Worker: el `UserModel` sí hacía falta (registro de modelos para las relaciones por nombre); se cambia por `import app.bootstrap.models`. Se borran dos líneas de `ignore_imports`.
- [x] B-113 [HALLAZGO][MATEU][BACKOFFICE] Mateu corta las etiquetas largas de los campos numéricos («Máximo de reacciones po…»): el campo es estrecho. Mirar si hay marcador de ancho o de disposición, o usar títulos más cortos y dejar el detalle en la ayuda. Plan [2026-11-29-backoffice-visual.md](../plans/archive/2026-11-29-backoffice-visual.md) (2026-11-29). Hecho (2026-11-30, fase B): el control numérico mide unos 190 px y ni `Colspan` ni `Style` lo ensanchan, así que 40 títulos numéricos se acortaron (23 caracteres como mucho) y lo quitado pasó a la ayuda. Un test lo comprueba. Queda para Mateu que el campo numérico se pueda ensanchar (hallazgo `2026-11-29-mateu-app-logo`).
- [ ] B-114 [BACKOFFICE] Borrar un ajuste secreto: hoy un secreto vacío significa «no cambiar», así que solo se puede reemplazar. Añadir una acción «Quitar» (vuelve al valor por defecto, queda en el historial) o restaurar desde el historial un cambio anterior a la primera escritura.
- [x] B-115 [HALLAZGO][PRIVACIDAD] El historial de Git conserva una IP interna en `.env.example` (commit `c2b562d`, líneas `OIDC_REDIRECT_URI` y `OIDC_ALLOWED_FRONTEND_DOMAINS`). En el 1.3b esas líneas se quitan del fichero, pero siguen en el historial. Decide el usuario si reescribir el historial antes de publicar. Cerrado 2026-11-29: el usuario acepta que siga en el historial; no se reescribe.
- [x] B-116 [HALLAZGO][MEDIA] Con tipos de vídeo configurables, `LocalVideoStorage._file_suffix` guarda como `.mp4` todo lo que no sea `.webm` (p. ej. `video/quicktime`). FFmpeg lo procesa por contenido, pero la descarga del original sale con extensión equivocada. Guardar la extensión según el tipo o el nombre original. ✅ (2026-11-26, 1.5d) La extensión sale del tipo (tabla fija de tipos de vídeo y, si no, la tabla interna de Python), luego de la del nombre si es corta y segura, y si no `.mp4`.
- [x] B-117 [BACKOFFICE] Pantallas de operación en Mateu (paso 1.3c), que hacía el backoffice viejo borrado el 2026-11-25: usuarios (listar, crear, editar, activar), vídeos (listar, moderar, reprocesar, borrar), cola y eventos del worker, auditoría. Mientras tanto, solo por la API (`/users`, `/admin`) o el comando `app`. Al terminar, se puede retirar el router `admin` (1.10). Hecho: usuarios (1.3c-1, 2026-11-25), vídeos (1.3c-2, 2026-11-25), cola y eventos del worker (1.3c-3, 2026-11-26), auditoría y panel (1.3c-4, 2026-11-26). Se puede pasar al 1.10.
  - ✅ 1.3c-1 Usuarios (2026-11-25): casos de uso en `accounts/application/user_management.py`, puerto `AuditLog` en `shared`, pantalla «Usuarios».
  - ✅ 1.3c-2 Vídeos (2026-11-25): `RetryVideoProcessing` en `media`, auditoría en `DeleteVideo`, pantalla «Vídeos».
  - ✅ 1.3c-3 Cola y worker (2026-11-26): cola y `worker_events` en `media`, pantallas «Cola» y «Eventos del worker».
  - ✅ 1.3c-4 Auditoría y panel (2026-11-26): lectura de la auditoría (`AuditTrail`), pantalla «Auditoría» y portada «Estado» como panel.
- [x] B-118 [HALLAZGO][MATEU][BACKOFFICE] Los listados de Mateu (abrir fila, guardar, crear) responden `NavigateTo /<ruta>` sin el prefijo `/backoffice`, y el navegador acaba en la API. Rodeado con `prefix_navigations` en `app/bootstrap/backoffice/mount.py` (reescribe las respuestas de `/backoffice/mateu/v3/sync`). Quitarlo cuando Mateu añada la base él mismo; avisar al autor de Mateu. Relacionado con B-111. Hecho (2026-11-30): el renderizador Primer de Mateu 3.0.11 pone él mismo `/backoffice` delante; `prefix_navigations` se quitó y las acciones devuelven la ruta sin prefijo.
- [x] B-119 [HALLAZGO][MATEU][BACKOFFICE] Los botones que genera el servidor Python de Mateu salen en inglés («New», «Edit», «Save», «Cancel», «Delete», «Back to list», aviso «Saved») aunque se use `locale="es"`, y el `Translator` no los cambia. Los del cliente sí salen en castellano. Ver si Mateu permite traducirlos o pedirlo. También sale en inglés la etiqueta de la búsqueda del listado («Text: …»), que es del cliente (visto en el 1.3c-4). Plan [2026-11-29-backoffice-visual.md](../plans/archive/2026-11-29-backoffice-visual.md) (2026-11-29). Rodeado (2026-11-30, fase B): `translate_mateu_texts` en `mount.py` traduce esos textos en las respuestas de sincronización (lista fija `MATEU_TEXTS`). Sigue en inglés lo que pone el navegador, no el servidor; quitar el rodeo cuando Mateu los traduzca.
- [x] B-138 [BACKOFFICE] Aspecto del backoffice: logo y favicon de Cliponomicon, color de marca, menú por grupos, modo oscuro, login con la marca y «Estado» como panel. Plan [2026-11-29-backoffice-visual.md](../plans/archive/2026-11-29-backoffice-visual.md) (2026-11-29). Hecho (2026-11-30): fases A y B.
- [x] B-120 [HALLAZGO][MIGRACIONES] `migrations/env.py` enumera los modelos a mano y no importa los de `settings` (paso 1.3a): `alembic check` propone borrar `setting_values` y `setting_changes`. Una migración con `--autogenerate` las borraría si no se revisa. También detecta que sobra el índice `ix_idempotency_records_user_id` (lo crea la migración pero el modelo no lo declara). Registrar todos los modelos (p. ej. importando `app.bootstrap.app_factory`) y alinear el índice. Hecho (2026-11-25): `app/bootstrap/models.py` registra todos los modelos, `env.py` lo usa, el modelo declara el índice y `tests/db/test_model_registry.py` avisa si falta un módulo; `alembic check` sin diferencias.
- [ ] B-121 [HALLAZGO][MATEU][BACKOFFICE] Mateu 3.0.6 marca las acciones `@list_toolbar_button` de un listado por capacidades con `bubble: true`; el cliente web las pasa a un componente padre que no existe y el clic se pierde sin petición. `MateuTest` no lo detecta. Rodeado con `keep_bulk_actions_local` en `app/bootstrap/backoffice/mount.py` (test en `tests/http/test_videos_backoffice.py`). Quitarlo cuando Mateu lo arregle; avisar al autor.
- [ ] B-122 [HALLAZGO][MATEU] En un listado `Navigable`, los métodos `@button`/`@toolbar` de la clase de detalle no salen: el detalle solo muestra «Back to list». No hay forma de poner una acción sobre un registro en su detalle (p. ej. «Reprocesar» un vídeo). Aquí se rodeó con `@list_toolbar_button` sobre filas marcadas. Propuesta: que el detalle pinte los botones de su clase y los despache con el id, como hace Java.
- [ ] B-123 [HALLAZGO][MATEU] `MateuTest` no reproduce la lógica del cliente web: pulsa una acción aunque venga con `bubble: true` sin padre que la recoja (B-121), así que los tests pasan y en el navegador falla. Propuesta: que `MateuTest` avise o falle cuando una acción burbujea y ningún componente la reclama.
- [x] B-124 [HALLAZGO][MEDIA] Reencolar un job (`POST /admin/queue/jobs/{id}/requeue`) nunca funcionaba: pasaba `getattr(job, "retry")` (el método de RQ, no la política de reintentos) a `enqueue`, que fallaba después de borrar el job, así que el job se perdía y la ruta respondía 404. Arreglado en el 1.3c-3 porque bloqueaba la pantalla «Cola» (2026-11-26): los reintentos salen de `ProcessingSettings`. Queda pendiente que, si el encolado falla, no se pierda el job (hoy se borra antes).
- [x] B-125 [HALLAZGO][AUDITORÍA] `admin_audit_entries.created_at` (y `worker_events.created_at`) se guardan en MySQL sin fracciones de segundo, así que varias acciones del mismo segundo salen en orden arbitrario en «Auditoría» (p. ej. «user.delete» antes que «user.create»). Opciones: `DATETIME(6)` con migración, o un orden de inserción propio. ✅ (2026-11-26, 1.5d) `created_at` pasa a `DATETIME(6)` en MySQL/MariaDB (migración `c4e8a1f7d2b9`) y lo pone el código en UTC (`utc_now`), sin valor por defecto en la base. Las filas antiguas conservan segundos enteros.
- [x] B-126 [HALLAZGO][LOGS] En las rutas síncronas, las líneas de log salen con `user_id=- username=- user_role=-` aunque el usuario esté autenticado: la dependencia de autenticación pone los contextvars en otro hilo (FastAPI copia el contexto) y no llegan a la ruta. Solo la línea final «Request completed» los lleva, porque el middleware los repone. Arreglo posible: leerlos del mismo «hueco» por petición que usa `actorid` (`app/shared/infrastructure/messaging/context.py`, paso 1.5a). ✅ (2026-11-26, 1.5d) `RequestUser` en `app/shared/infrastructure/logging.py`: un objeto por petición que rellenan los `set_*` y que lee el filtro de logs. `actorid` lee del mismo sitio.
- [ ] B-127 [CONFIG] Señal de recarga de ajustes por NATS (decisión 32d): al guardar una sección, mandar `cliponomicon.signals.settings.<sección>` con `EventBus.signal` y que cada proceso invalide esa sección de `settings_store`. Hoy solo hay el plan B (recarga cada 60 s en los otros procesos). Ya hay bus (1.5b).
- [x] B-128 [HALLAZGO][MEDIA] Un clip de 1 s o menos falla siempre al procesarse: la miniatura se saca con `-ss 00:00:01` y FFmpeg no encuentra fotograma (visto en Docker el 2026-11-26 con un clip de 1 s; con 3 s funciona). Por defecto no hay duración mínima, así que un usuario puede subirlo. Arreglo posible: sacar la miniatura en un punto relativo a la duración (p. ej. el 10 % o el primer fotograma si dura menos de 1 s). Hecho 2026-11-29 (plan de vistos, comentarios y miniatura, fase C): la miniatura sale del instante de Configuración › Miniaturas (0 s), siempre dentro del clip.
- [x] B-129 [HALLAZGO][TESTS][MENSAJERÍA] El contrato del bus contra NATS (`tests/integration/test_nats_event_bus.py`, `NATS_INTEGRATION_URL`) choca con el consumidor real `jobs`: `JOBS` es una cola de trabajo y NATS no deja dos consumidores con subjects que se solapan (`filtered consumer not unique on workqueue stream`). Además, si el ejecutor está en marcha, recoge la orden de prueba y la rechaza como «sin manejador». Hoy hay que parar `jobs` y borrar su consumidor antes de ejecutarlo. Propuesta: que los tests de integración usen un NATS propio (p. ej. un servicio de prueba en el compose) o streams con otro nombre. Visto en el 1.6d (2026-11-27). Hecho 1.7c (2026-11-27): servicio `nats-test` (profile `test`, `127.0.0.1:4223`) y `NATS_INTEGRATION_URL` apuntando a él.
- [x] B-070 [API][V2 RF-02/RNF-02] Vistos y no vistos:
  - Tabla usuario-clip con estado y metadatos de visualización: fecha, dispositivo y origen (carrusel, elección directa, búsqueda, enlace externo/Discord, marcado manual…).
  - Se crea en la primera visualización autenticada y se actualiza en las siguientes; las visitas anónimas no la generan.
  - El marcado manual conserva la relación.
  - Endpoints: uno individual y otro masivo (N clips o todos); el estado personal va incluido en el listado.
  - Decidido (decisión 33):
    - disparo explícito del frontend al empezar la reproducción;
    - rutas `POST /videos/{id}/views`, `PUT`/`DELETE /videos/{id}/seen` y `POST /videos/seen`;
    - campos `seen` y `seen_at` en los listados.
  - Plan [2026-11-29-vistos-comentarios-miniatura.md](../plans/archive/2026-11-29-vistos-comentarios-miniatura.md) (2026-11-29).
  - Hecho (2026-11-29, fase A): tabla `video_views`, rutas y `seen`/`seen_at` con el filtro `?seen=`. B-070 terminada.
- [x] B-071 [API][V2 RF-06.2] Comentarios:
  - Tabla de comentarios (clip, autor, texto, fecha) con CRUD.
  - Lineales en V2, con columna `parent` preparada pero sin usar.
  - Permisos (decisión 34):
    - el autor edita y borra los suyos;
    - el propietario del clip y los admins pueden borrar, no editar;
    - las ediciones se marcan como «editado»;
    - el borrado es lógico.
  - Respetar la ACL del clip.
  - Plan [2026-11-29-vistos-comentarios-miniatura.md](../plans/archive/2026-11-29-vistos-comentarios-miniatura.md) (2026-11-29).
  - Hecho (2026-11-29, fase B): tabla `video_comments`, rutas, `comment_count` y pantalla «Comentarios». B-071 terminada.
- [ ] B-072 [API][V2 RNF-06] Sugerencias de tags:
  - Tabla con quién sugiere, propietario destinatario, clip y tag propuesto.
  - El propietario acepta o rechaza; en ambos casos se elimina la sugerencia.
  - Al aceptar se reutiliza el tag por nombre o se crea, comparando sin mayúsculas ni espacios exteriores.
  - Validación por regex pendiente.
- [x] B-073 [API][V2 RF-05] Perfil de clipeador. Hecho 2026-11-29 (plan de clipeadores, carrusel y Discord):
  - Tabla que extiende al usuario y se habilita al subir el primer clip.
  - Datos: número de clips, categoría estrella (la de más clips, calculada) y clip estrella (lo elige el usuario en su perfil).
  - Endpoint de listado de clipeadores y de sus clips.
  - Decidido (decisión 35):
    - en caso de empate, gana la categoría del clip más reciente;
    - sin clips, el perfil se oculta y reaparece con el siguiente;
    - el clip estrella borrado queda vacío.
  - Plan [2026-11-29-clipeadores-carrusel-discord.md](../plans/archive/2026-11-29-clipeadores-carrusel-discord.md) (2026-11-29).
- [x] B-074 [WORKER][V2 RNF-11] Miniatura selectiva:
  - Elegir el instante (minuto/segundo) en la edición del vídeo; el worker extrae ese frame.
  - Subir una imagen propia. Hoy no hay endpoint para esto, aunque el documento de V2 lo da por hecho.
  - Por defecto, el primer frame (hoy se usa el segundo 1).
  - Decidido (decisión 36):
    - `at_seconds` con decimales;
    - `PUT`/`DELETE /videos/{id}/thumbnail`;
    - imágenes JPEG, PNG o WebP normalizadas por el worker;
    - instante por defecto configurable, 0 s.
  - Trabajos nuevos del worker: `jobs.media.thumbnail.extract` y `jobs.media.thumbnail.normalize`, en un flujo del orquestador «cambio de miniatura» (B-093). Eventos `media.thumbnail.updated` y `media.thumbnail.failed`.
  - Plan [2026-11-29-vistos-comentarios-miniatura.md](../plans/archive/2026-11-29-vistos-comentarios-miniatura.md) (2026-11-29).
  - Hecho (2026-11-29, fase C): rutas, flujo `media.thumbnail.change`, estado en el detalle y ajustes «Miniaturas». B-074 terminada.
- [ ] B-075 [API][V2 RF-06.1] Reacciones con emoji libre:
  - El contrato ya admite texto o emoji.
  - El máximo por usuario y clip pasa a configurarse en el backoffice (B-064).
  - Revisar si `reaction_type` de 32 caracteres basta para secuencias de emoji compuestas, y la colación de MySQL.
- [ ] B-076 [API][V2 RNF-03/RF-11] Imágenes de categorías:
  - Intermediario de búsqueda en SteamGridDB para elegir imágenes concretas y descargarlas al storage, en vez de guardar solo la URL.
  - Subida de imagen propia para categorías custom. Hoy solo se aceptan URLs; las columnas BLOB existen pero no se rellenan.
  - Tipos de imagen por concretar.
- [x] B-077 [API][V2 RNF-12] Espacio ocupado: tamaño de cada vídeo y espacio total en los endpoints del backoffice. Hecho 2026-12-15: en las pantallas «Vídeos» y «Estado», con lo que queda libre en el disco; la API no cambia (respuesta del usuario).
- [x] B-078 [WORKER][V2 RNF-07] Carrusel diario. Hecho 2026-11-29 (plan de clipeadores, carrusel y Discord):
  - Job diario (B-066) que elige 5 clips aleatorios entre los completamente públicos (B-068) y los guarda en caché en Redis.
  - Endpoint de lectura.
  - Decidido (decisión 37):
    - selección completamente aleatoria;
    - con menos de 5, los que haya;
    - si se pierde la caché, se recalcula;
    - al leer, se filtran los que ya no son públicos.
  - Plan [2026-11-29-clipeadores-carrusel-discord.md](../plans/archive/2026-11-29-clipeadores-carrusel-discord.md) (2026-11-29).
- [x] B-079 [API][V2 RNF-09] Discord V2. Hecho 2026-11-29 (plan de clipeadores, carrusel y Discord):
  - Webhooks configurables desde el backoffice por tipo de aviso: nuevos clips públicos y carrusel diario.
  - Primera tarea: prueba real en Discord con una página Open Graph de ejemplo, para confirmar la reproducción, los límites y los formatos.
  - `GET /share/{id}` con etiquetas Open Graph y redirección al frontend. El vídeo solo se sirve si el clip es visible para anónimos y tiene la acción «insertar» (decisión 43).
  - Acción «insertar» en la ACL (B-068).
  - Avisos limitados a contenido público.
  - Plan [2026-11-29-clipeadores-carrusel-discord.md](../plans/archive/2026-11-29-clipeadores-carrusel-discord.md) (2026-11-29).
- [ ] B-137 [API] Comprobar la tarjeta de `/share/{id}` en Discord (miniatura y vídeo que se reproduce) cuando haya entorno de desarrollo con dominio público. El webhook ya se probó (2026-11-29); con `localhost` Discord solo muestra el enlace. Con `app discord-probe <clip>`.

Anteriores a V2:

- [ ] B-017 [API] Auditoría fuera de las rutas admin: crear categoría, importar categoría Steam, editar vídeo, borrar vídeo, retry, requeue y borrar job.
- [ ] B-018 [API] Errores HTTP unificados: payload con `code`, `detail`, `request_id` y `metadata`.
- [-] B-019 [AUTH] Enlace entre cuenta local y OIDC. Sustituido por B-082 (fusión de cuentas de V2, RNF-01).
- [ ] B-020 [API] Trazabilidad de SteamGridDB: guardar `steamgriddb_asset_id`, score y autor de los grids elegidos.
- [-] B-021 [API] Refrescar thumbnails de SteamGridDB sin recrear la categoría. Sustituido por B-076.
- [-] B-022 [API] Elección manual de grids antes de importar. Sustituido por B-076.
- [-] B-023 [API] Imágenes propias en categorías custom. Sustituido por B-076.
- [ ] B-024 [API] Contadores de reproducciones y descargas, con eventos `video.stream.opened` y `video.download.opened`. Relacionado con B-070, pero distinto: también cuenta las visitas anónimas.
- [ ] B-025 [API] Categorías y tags en las respuestas admin de list/detail de vídeo.
- [ ] B-026 [WORKER] Progreso: publicar el progreso aproximado en Redis (`video:processing:{video_id}:progress`) y persistir los puntos de control importantes.
- [ ] B-027 [WORKER] Número de intento: registrar el intento real de entrega (el contador de JetStream, B-089) y enlazarlo con `video_processing_errors.attempt`.
- [ ] B-028 [WORKER] Limpieza periódica de huérfanos: archivos huérfanos, salidas temporales y borrados físicos fallidos. Se apoya en el scheduler de B-066.
- [ ] B-029 [BACKOFFICE] Tarjetas de salud en el dashboard: subidas y fallos de las últimas 24 h, tiempo medio de procesado y cola pendiente.
- [ ] B-030 [BACKOFFICE] Eventos críticos en el dashboard: los últimos, con acceso directo al vídeo o job.
- [ ] B-031 [BACKOFFICE] Filtros de vídeos: categoría, tag, propietario, fechas, duración y estado de error.
- [ ] B-032 [BACKOFFICE] Pantalla de gestión de categorías: source, appid, thumbnails, número de vídeos y acciones de refresco.
- [ ] B-033 [BACKOFFICE] Raw logs: copiar una línea o el log JSON y filtrar por request_id/job_id/video_id.
- [x] B-034 [INFRA] Endpoint de diagnóstico de configuración no sensible: hecho, `GET /admin/config` (verificado el 2026-11-16).
- [ ] B-035 [DOCS] README al día: añadir los endpoints que faltan (o remitir a `docs/notes/api.md`); `tag_ids` en vez de `tags`; quitar `MAX_BULK_VIDEO_UPLOADS`; documentar `REFRESH_TOKEN_EXPIRE_DAYS`, `OIDC_ADMIN_GROUP`, `MAX_VIDEO_TAGS`, `PUBLIC_CLIP_BASE_URL` y `DISCORD_WEBHOOK_*`; corregir los puertos de dev (`0.0.0.0`) y la activación del venv en Linux; quitar Discord de pendientes.
- [ ] B-036 [DOCS] CHANGELOG: añadir la 1.2.0 con lo hecho desde la 1.1.0 (OIDC, refresh tokens, backoffice, tags, ordenación, Discord, etc.).
- [-] B-037 [AUTH] Revocación de refresh tokens. Sustituido por B-067.
- [ ] B-038 [AUTH] Rol por grupo OIDC: hoy `OIDC_ADMIN_GROUP` solo se aplica al crear la cuenta. Decidido (decisión 44):
  - opción del backoffice «Cliponomicon» (por defecto, solo al crear) o «el proveedor» (en cada login);
  - el superusuario nunca baja de rol automáticamente;
  - bajar de rol revoca las sesiones.
- [ ] B-039 [INFRA] Versiones de dependencias fijadas: en `requirements/*.txt` (o lockfile) y revisar si `httpx2` sobra en `dev.txt`.
- [ ] B-040 [INFRA] Entrega de vídeo por Nginx: usar `X-Accel-Redirect` en vez de `FileResponse` desde Uvicorn en producción. Debe respetar las ACL (B-068) y los enlaces temporales (B-069).
- [x] B-130 [DOCS] Organizar la documentación de agentes como el frontend: plan `docs/plans/archive/2026-11-27-agentes-como-sirius.md` (2026-11-27).
- [ ] B-131 [TESTS] Tests dentro de Docker: una etapa o imagen de desarrollo con pytest, para que `./run check` ejecute lo mismo en cualquier equipo y en la CI. Hoy usa el `.venv` local.
- [ ] B-132 [INFRA] Fijar ruff en `requirements/dev.txt` (hoy `./run` usa el ruff del equipo, 0.14.4, si no está en `.venv`) y, si se quiere, su configuración en el repo. Es una dependencia nueva: se acuerda antes.
- [ ] B-133 [DOCS][HALLAZGO] Los flujos 1 (servicios) y 2 (dependencias entre módulos) de `docs/notes/architecture.md` describen la fase 0: no salen NATS, el rol worker (`app worker`), `orchestration` ni `settings`, y el grafo de imports no es el actual. Regenerar el 2 a partir de los imports y actualizar el 1. Encontrado en la fase C de `docs/plans/archive/2026-11-27-agentes-como-sirius.md`.
- [x] B-134 [API] Retirar `worker_events`: el procesado deja de escribir en ella en el 1.8a y los arranques de jaimito se van con RQ en el 1.8b. Borrar la pantalla «Eventos del worker», sus casos de uso, `WorkerEventLog` y la tabla con su migración (acordado 2026-11-27). Hecho 2026-12-15.
- [ ] B-135 [PERF] Caché en Redis de «usuario activo»: hoy cada petición autenticada lee el usuario en MySQL para comprobar que existe y está activo. Decidido en el 1.9 seguir con MySQL (2026-11-28); se retoma si esa lectura pesa.
- [x] B-136 [AUTH][SEC] Revocar las sesiones al cambiar la contraseña desde la API (`ChangePassword`) y al desactivar un usuario. Hoy solo lo hace `app reset-password`; el refresh ya rechaza a un inactivo, pero sus sesiones quedan abiertas si se reactiva. Fuera del 1.9a (2026-11-28). Hecho 1.9c.

## Prioridad baja

V2, las más pesadas o con más decisiones abiertas:

- [ ] B-097 [INFRA] Fichero de bloqueo de dependencias: generar con `uv` un lock con todas las dependencias (también las transitivas), para instalaciones idénticas al 100 %. Hoy solo se fijan las dependencias directas en `requirements/*.txt` (paso 0.1).
- [ ] B-095 [SEC] Grupos de usuarios como sujeto de las ACL. Hoy no hacen falta. El modelo de reglas (sujeto = tipo + id, decisión 27a) ya lo permite; los grupos se gestionarían como una entidad más, desde la gestión de entidades del backoffice.
- [ ] B-094 [OBS] Trazas con OpenTelemetry: gráficos de tiempos por paso (API → outbox → NATS → orquestador → worker). Opcional, para no añadir piezas a la instalación del owner por defecto. Parte del `correlationid` ya decidido (decisión 14).
- [x] B-080 [WORKER][V2 RF-08] Backups:
  - Plan [2026-12-01-copias-seguridad.md](../plans/archive/2026-12-01-copias-seguridad.md): fases A (2026-12-01), B (2026-12-02), C y D (2026-12-08) hechas.
  - Copias de la base de datos y del storage de vídeos separadas, que se puedan reunir para recuperar.
  - Configuración de destino, frecuencia, máximo de copias y borrado, solo para el owner, desde el backoffice.
  - Las ejecuta el worker (B-066).
  - Decidido (decisión 38a):
    - configuración independiente por tipo;
    - vídeos incrementales;
    - lista de destinos (carpetas) en el backoffice, con destino cambiable y copia completa al cambiar;
    - registro de copias con destino, ruta, checksum y emparejamiento.
  - Formatos decididos (38b): volcado nativo por motor (puerto `DatabaseBackupTool`), y vídeos como ficheros normales con `manifest.json`.
  - Restauración (38c): comando `app restore <copia>` (por ruta; el id se descartó el 2026-12-08), con modo mantenimiento, verificación de checksums, migraciones y confirmación. El backoffice solo lista las copias y muestra el comando.
- [ ] B-081 [API][V2 RF-09] Importación y exportación:
  - Exportar e importar la base de datos desde el backoffice, eligiendo qué tablas o componentes incluir.
  - La importación es aditiva por UUID: si coincide se omite y se informa en el resultado.
  - Los clips sin propietario en destino quedan sin usuario y se muestran como «Anónimo».
  - El diff interactivo queda para V3.
  - Formato neutro, independiente del motor, para que sirva también para mudarse de MySQL, MariaDB o PostgreSQL a otro motor (B-096):
    - JSON Lines comprimido por tabla o componente;
    - un manifest con la versión del esquema;
    - sin vídeos dentro.
  - Componentes, dependencias y reglas de importación decididos (decisión 39).
- [x] B-082 [AUTH][V2 RNF-01] Fusión de cuenta local y SSO. Hecho 2026-12-01. Plan [2026-11-30-fusion-cuentas.md](../plans/archive/2026-11-30-fusion-cuentas.md) (2026-11-30):
  - Comparador en el backoffice para elegir la cuenta superviviente, la que se elimina y el valor final de cada campo.
  - Se conserva el UUID de la elegida y se unifican las relaciones.
  - Se revocan las sesiones de ambas cuentas (B-067).
  - La cuenta resultante solo entra por SSO.
  - Conflictos resueltos (decisión 40):
    - reasignación de lo propio;
    - deduplicación de favoritos, vistos y reacciones;
    - en las ACL, gana el bloqueo;
    - flujo del orquestador con `accounts.users.merged`.
- [ ] B-083 [API][V2.1 RF-04] MultiPOV (aplazado a V2.1, a debatir):
  - Composición persistida: clips, posición en el canvas, y tiempo y audio de cada uno.
  - El worker genera el vídeo sin audio y guarda las pistas de audio por separado.
  - Visionado parcial: un error por cada elemento sin permiso.
  - Pendiente de debatir: si componer exige aprobación de los otros propietarios. Hay una propuesta de partida en `docs/notes/decisions.md` › punto 41.
- [ ] B-084 [API][V2.1 RNF-04] Modo demo (aplazado a V2.1): flag de instancia que limita funcionalidades. La lista de funcionalidades y RNF-04.1/04.2 están sin definir.
- [ ] B-091 [API] API asíncrona: pasar rutas, repositorios y sesión a `async` (SQLAlchemy async y un driver de MySQL asíncrono), con tests adaptados. Solo cuando haya un motivo medible (concurrencia, latencia en ficheros o llamadas externas). Hasta entonces la API es síncrona y solo la mensajería es asíncrona.
- [ ] B-085 [AUTH] SSO genérico: descubrimiento OIDC por `.well-known/openid-configuration` y claim de grupos configurable. Hoy los endpoints por defecto usan rutas de Keycloak. Propuesta técnica, no viene del documento de V2.

Anteriores a V2:

- [ ] B-041 [API] Fórmula de popularidad: hoy `video_popularity_score` es `favorite_count * 3 + favorite_count`. Incluir favoritos, reacciones, reproducciones, descargas y antigüedad.
- [-] B-042 [API] Puerto de dominio para notificaciones Discord. Sustituido por B-079.
- [x] B-043 [API] Proveedor HTTP para Discord Webhooks con timeout, logs y errores no bloqueantes: hecho (verificado el 2026-11-16).
- [x] B-044 [WORKER] Aviso de Discord al quedar `ready`, nunca en `pending`: hecho.
- [-] B-045 [WORKER] Flag para publicar en Discord vídeos `is_registered_only`. Sustituido por la regla ACL de embed de B-079.
- [x] B-046 [WORKER] Sin duplicados de Discord en reintentos: idempotencia por video_id/evento. Hecho 2026-11-29 (plan de clipeadores, carrusel y Discord).
- [-] B-047 [WORKER] Cola separada para notificaciones Discord con reintentos. Sustituido por B-079.
- [ ] B-048 [BACKOFFICE] Estado de la notificación Discord por vídeo: pendiente, enviada, fallida u omitida por privacidad.
- [ ] B-049 [TESTS] Tests unitarios de los payloads de eventos operativos y auditoría.
- [ ] B-050 [TESTS] Tests HTTP que comprueben que las operaciones admin generan los audit entries esperados.
- [ ] B-051 [TESTS] Tests de Discord: comprobar que un fallo del webhook no cambia el estado `ready`. El payload ya tiene tests en `tests/notifications/test_discord_webhook.py`; el aviso, en `tests/notifications/test_notices.py`.
- [ ] B-052 [DOCS] Catálogo de event_type: metadata esperada y cómo depurar por request_id/video_id/job_id.
- [ ] B-053 [DOCS] Playbook de incidencias: Redis caído, fallo de FFmpeg, storage missing, upload 413, SteamGridDB 401/404.
- [x] B-054 [API] Ficheros vacíos: `app/bootstrap/{container,extension,routes}.py`, `config/env.py` y `users/application/user_service.py`. Eliminarlos o darles uso. Hecho 2026-11-29: borrados los cuatro que quedaban (`user_service.py` ya no existía).
- [x] B-055 [API] `ReactToVideo.set` tiene dos ramas idénticas: simplificar. Hecho 2026-11-29.
- [ ] B-056 [API] Caso de uso para `admin`: el módulo no tiene `domain/` ni `application/`. Valorar extraer la lógica de las rutas (retry, requeue, edición de usuarios).
- [x] B-057 [API] Configuración inyectada (hecho en el 1.3b: el `wiring.py` lee la sección y la pasa por constructor): casos de uso como `ReactToVideo` leen `config.settings` directamente; pasarla por constructor. Conviene hacerlo junto con B-064.
- [ ] B-058 [API] Asociación opcional entre vídeos y juegos de Steam (`steam_games`).
- [ ] B-059 [API] Subida por chunks, por si los límites actuales de fichero o proxy se quedan cortos.
- [ ] B-060 [TESTS] Tests de integración de punta a punta con Redis y MySQL reales y el worker ejecutando FFmpeg.
- [-] B-061 [INFRA] Unificar los compose. Fuera del alcance del backend: el compose final lo monta devops en su pipeline. El backend mantiene solo `docker-compose.dev.yml` para desarrollar.
- [-] B-062 [AUTH] Logout. Sustituido por B-067.
- [ ] B-063 [SEC] Revisión de seguridad completa con `docs/rules/security.md`: subidas, permisos y CORS.
- [x] B-092 [INFRA] Retirar los compose de producción: borrar `docker-compose.yml`, `docker-compose-reverse-proxy.yml` y `deploy/nginx/` cuando devops tenga su compose final en la pipeline. Se mantienen como referencia hasta entonces. Es la última tarea; el backend conserva solo `docker-compose.dev.yml`. Hecho 2026-11-27, antes de lo previsto por decisión del usuario: los compose los construye devops.
