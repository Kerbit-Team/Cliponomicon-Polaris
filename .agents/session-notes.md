# Notas de sesión y estado

Memoria de continuidad entre sesiones de trabajo. Añadir entradas nuevas arriba.
Aquí va el historial; el trabajo pendiente vive en `.agents/backlog.md`.
No incluir datos privados (IPs, hostnames, dominios internos, credenciales).

## 2026-11-27: fase 1, paso 1.7b (supervisor: escalado)

- `ScalingPolicy` (pura), `CrewState`, `SystemResources` y `ContainerResources` (cgroup v2/v1 y `/proc`),
  `EventBus.backlog` (`Backlog`), marca de ocupado por hijo, `max_ack_pending` = máximo de procesos y eventos
  `worker.started`, `worker.scaled` y `worker.stopped` por el outbox.
- Probado en Docker con un contenedor suelto (mín. 1, máx. 3, 2 s entre cambios, 1 min sin trabajo) y el servicio `jobs`
  parado: con 300 y luego 1500 órdenes de borrado de clips inventados sube a 2 y a 3; luego baja de uno en uno, un minuto
  cada vez. El consumidor `jobs` quedó con `max_ack_pending` 3, y con 11 (12 núcleos − 1) al volver a los valores normales.
  Los 7 eventos `worker.*` llegaron a EVENTS. Ajustes devueltos, eventos y notas de prueba borrados.
- Ojo: con varios contenedores, `max_ack_pending` limita toda la instancia al máximo de uno (comparten consumidor).
- 505 tests. Siguiente: 1.7c (visibilidad, compose y B-129).

## 2026-11-27: fase 1, paso 1.7a (supervisor: cuadrilla y apagado)

- Plan del 1.7 aprobado en tres subpasos (a: cuadrilla y apagado; b: escalado; c: visibilidad, compose y B-129).
  Decisiones: `app worker` sin pieza es el supervisor; servicio `supervisor` en el compose de desarrollo hasta el 1.8, que
  pasa a llamarse `worker` al retirar RQ; latidos en MySQL (`worker_nodes`).
- `WorkerPool` (puerto), `ProcessWorkerPool` (`spawn`, `nice`, SIGTERM → `JobAborted` → `nak`), `Supervisor` con piezas en
  hilos, ajustes «Supervisor». `orchestration.wiring.orchestrator_service` para compartir bus y candado.
- Probado en Docker con un contenedor suelto: dos hijos; `kill -9` a uno y lo sustituye; con los servicios sueltos parados,
  su relay y su orquestador toman el relevo y un borrado de clip termina entero por el supervisor; parada ordenada
  (hijos, orquestador, relay) con código 0. Ajuste devuelto a su valor y datos de prueba borrados.
- Al limpiar se borró también el flujo real de la purga programada (se lanzó hoy a las 18:04 UTC como hora perdida). El
  script de limpieza ahora borra solo los flujos de los clips de prueba.
- 488 tests. Siguiente: 1.7b (escalado).

## 2026-11-27: fase 1, paso 1.6d (pantallas de orquestación); el 1.6 queda terminado

- Pantallas «Flujos» (filtros, detalle con pasos, «Cancelar»), «Flujos muertos» («Reintentar», «Descartar») y «Tareas
  programadas» («Lanzar ahora» y edición con «cada día a las…» o «cada N horas»). Actuar es de `super_admin` y se audita.
- «Estado» suma flujos en curso y muertos, filas sin publicar del outbox y trabajos pendientes en `JOBS`. El bus gana
  `stored_messages(stream)`.
- Motor: `cancel`, `retry` y `discard`, con candado de fila (`SELECT … FOR UPDATE`) también en el orquestador.
- Probado en Docker:
  - con el ejecutor parado, el paso pasó por «sin respuesta», el reintento y quedó muerto;
  - «Reintentar» en la pantalla y, al arrancar el ejecutor, el flujo terminó (los dos resultados viejos se ignoraron) y se
    borraron los ficheros;
  - «Lanzar ahora» la purga;
  - los ajustes de Orquestación se bajaron para la prueba y se devolvieron después; datos de prueba borrados.
- Hallazgo B-129: el contrato del bus contra NATS choca con el consumidor real `jobs`.
- 475 tests. Siguiente: 1.7 (supervisor y escalado).

## 2026-11-26: fase 1, paso 1.6c (scheduler)

- Scheduler dentro del orquestador: `ScheduleDefinition` en código (`SCHEDULES`), tabla `schedules` (migración
  `4f75a3ce6747`), `Scheduler.sync` al tomar el relevo y `tick` en cada vuelta. Dependencia nueva `cronsim==2.8`
  (la 2.9 tenía solo 3 días).
- Ajuste nuevo en Orquestación: zona horaria de las tareas (UTC por defecto, validada con `zoneinfo`).
- Primera tarea: purga diaria de flujos (03:30, «lanzar al iniciar»), con su orden `orchestration.flows.purge`.
- Probado en Docker: con el orquestador parado y la hora vencida, al arrancar lanza la purga una vez y el flujo termina.
  Datos de prueba borrados; queda la fila real de la tarea en `schedules`.
- 449 tests. Siguiente: 1.6d (pantallas).

## 2026-11-26: fase 1, paso 1.6b (ejecutor de trabajos y flujo piloto)

- `JobRunner` (`app worker jobs`, servicio `jobs` en el compose de desarrollo), `JobRoute` y `PermanentJobError` en
  `shared`. El bus gana `in_progress()` y `ack_wait_seconds` en `fetch` (contrato del bus probado contra NATS).
- Ajuste nuevo en Mensajería: «Aviso de trabajo en marcha» (30 s).
- Flujo piloto `videos.clip.deletion`: `DeleteVideo` ya no borra ficheros; lo hace `jobs.media.files.delete`
  (`DeleteClipFilesHandler`). Al quitar esa dependencia de `videos` a `media` sale una línea B-086 de `.importlinter`.
- Cambio respecto al plan: las rutas de trabajos de cada módulo van en su `wiring.py` (`JOB_ROUTES`), no en `public.py`,
  porque el contrato de capas no deja que `public.py` llegue a la infraestructura. En `public.py` queda la orden.
- El orquestador y el ejecutor avisan al relay al escribir en el outbox (antes, cada salto esperaba la revisión de 5 s).
- Probado en Docker: borrar un clip borra sus 6 ficheros y el flujo termina en 0,05 s. Datos de prueba borrados.
- 437 tests. Siguiente: 1.6c (scheduler).
- Para devops: los compose de producción necesitarán también un servicio con `app worker jobs`.

## 2026-11-26: fase 1, paso 1.6a (orquestador)

- Plan del 1.6 aprobado en cuatro subpasos (a: orquestador; b: ejecutor y flujo piloto de borrado de ficheros; c: scheduler;
  d: pantallas). Piloto elegido por el usuario: `videos.clip.deleted` → `jobs.media.files.delete`.
- Módulo `orchestration` (`.importlinter`: contrato propio y capas). Tablas `flows` y `flow_steps` (migración
  `e9fbcae40717`). `JobOrder`, puerto `Outbox` y eventos `worker.job.*` en `shared`.
- Proceso `app worker orchestrator` con candado; servicio `orchestrator` en el compose de desarrollo.
- Probado en Docker: el orquestador consume los eventos de un clip (sin flujos todavía) y, al matar el activo, otro toma el
  relevo. Datos de prueba borrados; queda el consumidor duradero `orchestrator`, que es el real.
- 428 tests. Siguiente: 1.6b.
- Para devops: los compose de producción necesitarán también un servicio con `app worker orchestrator`.

## 2026-11-26: fase 1, paso 1.5d (hallazgos propios)

- Commit `43a6980` con los pasos 1.3c-3 a 1.5c (pedido por el usuario; sin push).
- B-126: `RequestUser` por petición en `logging.py`; las líneas de log de las rutas llevan ya `user_id` y `username`
  (comprobado en Docker con «Video uploaded»). Sustituye al hueco del 1.5a; `actorid` lee del mismo sitio.
- B-125: `DATETIME(6)` en `admin_audit_entries.created_at` y `worker_events.created_at` (migración `c4e8a1f7d2b9`); la fecha
  la pone el código (`utc_now`). Ojo al desplegar: un proceso con el código viejo que siga vivo tras la migración no puede
  escribir esas filas (no hay valor por defecto en la base). Se vio al reiniciar el worker: su evento de apagado falló, sin
  más efecto porque `record_worker_event_safely` atrapa el error. Migrar y reiniciar a la vez.
- B-112: import quitado en `read_model.py`; en el worker se cambia por `import app.bootstrap.models`. Dos líneas menos en
  `ignore_imports`. `ruff` ya no da avisos.
- B-116: extensión del original según el tipo (tabla fija), luego el nombre, luego `.mp4`.
- Hallazgo B-128: un clip de 1 s falla siempre en la miniatura (se saca en el segundo 1). Para pruebas, usar clips de 3 s o más.
- 414 tests. Siguiente: 1.6 (orquestador y scheduler), que necesita su plan.

## 2026-11-26: fase 1, paso 1.5c (relay del outbox)

- `OutboxRelay` en `app/shared/infrastructure/messaging/relay.py`: publica en orden, para al primer fallo, purga cada hora.
  Una sola instancia activa por el candado `outbox-relay`; las demás esperan.
- La API avisa al relay tras cada commit con eventos (`notify_outbox_written` → `signal_relay`). `EventBus.signal` ya no
  espera ni lanza errores; el contrato del bus se ajustó a eso. Los tests HTTP desactivan el aviso (`tests/conftest.py`).
- Sección «Mensajería» (`app/bootstrap/messaging.py`) y orden `app worker relay` (`app/bootstrap/worker_cli.py`, aparte para
  que `app generate-key` no cargue `config.settings`). Servicio `relay` en `docker-compose.dev.yml`.
- Probado en Docker: subida publicada en 0,21 s; con el relay parado el mensaje queda pendiente y sale al arrancarlo; con dos
  relays solo uno publica, y al matar el activo con `docker kill` el otro toma el relevo. Los eventos leídos del stream llevan
  `correlationid` (el `X-Request-ID`) y `actorid`. Datos de prueba borrados (outbox, stream, cuenta, ficheros).
- Nuevo B-127: la señal de recarga de ajustes por NATS (decisión 32d) sigue sin hacer.
- 407 tests. Siguiente: 1.5d (hallazgos propios).
- Para devops: los compose de producción necesitan, además de `nats`, un servicio con `app worker relay`.

## 2026-11-26: fase 1, paso 1.5b (NATS y `EventBus`)

- Servicio `nats` (`nats:2.15.3-alpine`, JetStream en disco, volumen `nats_data`) en `docker-compose.dev.yml`; `api` y
  `worker` esperan a que esté sano. Dependencia `nats-py==2.16.0` (la 2.17.0 tenía 9 días). Variable `NATS_URL`.
- Los compose de producción no se han tocado (son de devops): necesitan el mismo servicio `nats` con JetStream y volumen, y
  `NATS_URL` en `api` y `worker`.
- Puerto `EventBus`, adaptador `JetStreamEventBus` (bucle asyncio propio en un hilo) y `FakeEventBus`. Contrato común probado
  con el doble y con NATS real dentro del contenedor (1,9 s). Con NATS caído, `publish` falla en ~3 s con `PublishError`.
- Confirmado por el usuario: paso 1.5d de hallazgos propios (B-126, B-125, B-112, B-116) tras el 1.5c y antes del 1.6. Los
  `[MATEU]` esperan a una aportación o versión de Mateu; B-115 (historial de Git) lo decide el usuario antes del próximo push.
- 398 tests. Siguiente: 1.5c (relay).

## 2026-11-26: fase 1, paso 1.5a (eventos y outbox)

- El 1.5 se parte en tres: 1.5a eventos y outbox (hecho), 1.5b NATS y `EventBus`, 1.5c relay (`app worker relay` hasta el 1.7).
- `DomainEvent`, `Envelope` (CloudEvents) y `RecordsEvents` en `app/shared/domain/events.py`. `UnitOfWork.track()`: al
  confirmar, los eventos de las entidades van al `outbox` en la misma transacción. Tablas `outbox` y `processed_messages`.
- `Video` emite `videos.clip.created` y `videos.clip.deleted`; se escriben en el outbox pero nadie los publica todavía.
- `actorid` llega por un «hueco» por petición (`open_actor_slot` en el middleware, `remember_actor` en la autenticación y en
  `backoffice_actor()`), porque los contextvars puestos en una dependencia síncrona no llegan a la ruta. Hallazgo B-126: por lo
  mismo, los logs de las rutas salen con `user_id=-`.
- Probado en Docker: subida y borrado por la API real dejan dos filas en orden con su `correlationid` (el `X-Request-ID`) y
  `actorid`. Datos de prueba borrados. Sin probar: el `actorid` de un borrado desde el backoffice.
- 395 tests. Siguiente: 1.5b.

## 2026-11-26: fase 1, paso 1.4 (candado distribuido)

- Puerto `DistributedLock` (`app/shared/domain/locks.py`) y adaptador `MySqlDistributedLock` (`GET_LOCK` sobre una conexión
  propia con `NullPool`; vale para MariaDB). `get_distributed_lock()` en `app/shared/wiring.py`; otros motores dan error (B-096).
- Aún no lo usa nadie: el primero será el relay del outbox (1.5).
- Contrato común probado con el doble y con MySQL real dentro del contenedor (incluido matar la conexión del dueño).
  386 tests. Siguiente: 1.5 (NATS, bus, outbox y relay).

## 2026-11-26: paso 1.3c-4, «Auditoría» y panel (cierra el 1.3c y B-117)

- Lectura de la auditoría en `shared`: puerto `AuditTrail` y `SqlAlchemyAuditTrail`. Pantalla «Auditoría» de solo lectura en
  `app/shared/entrypoints/audit_backoffice.py`; `/admin/audit` usa el mismo puerto (misma respuesta).
- La portada «Estado» sale de `accounts` y pasa a `app/bootstrap/backoffice/status.py` (`gather_overview`): usuarios, clips
  por estado (con el `total` del listado de clips, sin consulta nueva), cola (`QueueSummary` de `media`, con workers
  conectados) y últimos 5 clips fallidos. `/admin/dashboard` usa también `QueueSummary`.
- Tests: fixture `quiet_status_panel` en `tests/conftest.py` para los tests que abren el menú (la portada ya no se rellena
  desde `accounts`).
- Hallazgos: B-125 (orden de la auditoría dentro del mismo segundo); B-119 ampliado con «Text:» de la búsqueda.
- Probado en Docker: tres acciones auditadas, búsqueda, detalle con antes/después y panel. Datos de prueba borrados.
  383 tests. Siguiente: 1.10 (retirar el router `/admin`).

## 2026-11-26: paso 1.3c-3, pantallas «Cola» y «Eventos del worker»

- La cola RQ y `worker_events` pasan de `admin` a `media`: `media/domain/operations.py` (puertos), casos de uso en
  `media/application/queue_operations.py` (reencolar, borrar y vaciar fallidos solo super admin, auditados también si
  fallan), adaptadores `queue_admin.py` y `worker_events.py` (misma tabla, `alembic check` sin cambios). El worker guarda
  sus eventos con `media.public.record_worker_event`. `admin` los usa por wiring; tres excepciones menos en `.importlinter`.
- Pantallas en `media/entrypoints/backoffice.py`: «Cola» (filtro por estado; Reencolar, Delete y Vaciar fallidos) y
  «Eventos del worker» (paginada en la base, búsqueda, filtros, detalle con metadatos). Sin vista de consola aparte.
- `backoffice_actor()` y `require_super_admin()` en `app/shared/entrypoints/backoffice.py`, para las pantallas de todos
  los módulos (los usa también Vídeos).
- B-124 (hallazgo, arreglado porque bloqueaba): reencolar nunca funcionó y perdía el job. Test de integración en
  `tests/integration/test_processing_queue_admin.py`; el contenedor no trae `pytest`, se probó ejecutando su cuerpo.
- Mateu: nuevas entradas `[MATEU]` (B-122, B-123); todo lo de Mateu va etiquetado así.
- Probado en Docker con el worker parado: reencolar y borrar desde la pantalla, eventos y detalle. Datos de prueba
  borrados. 375 tests. Siguiente: 1.3c-4 (auditoría y panel).

## 2026-11-25: paso 1.3c-2, pantalla «Vídeos»

- Pantalla `videos` (`videos/entrypoints/backoffice.py`) para admin y super admin: listado paginado en la base, búsqueda
  por título, filtros de estado y visibilidad, detalle con variantes y último error.
- «Reprocesar» (con confirmación) y «Borrar» actúan sobre las filas marcadas; solo super admin. Los botones propios no
  salen en el detalle `Navigable`, por eso van en la barra del listado (`@list_toolbar_button`).
- Caso de uso nuevo `RetryVideoProcessing` en `media` (lo usan la ruta pública, `admin` y la pantalla). `DeleteVideo`
  audita si un super admin borra un clip ajeno. `Actor` añade `name`. `VideoListFilters` filtra por estado y visibilidad.
- B-121 (hallazgo): Mateu 3.0.6 hace que esas acciones de barra se pierdan en el navegador; rodeado con
  `keep_bulk_actions_local` en `mount.py`. `MateuTest` no lo detecta: probar siempre en el navegador.
- Probado en Docker: subida de dos clips, reprocesado (Pendiente → Listo, auditado) y borrado. Datos de prueba borrados.
  352 tests. Siguiente: 1.3c-3 (cola y worker).

## 2026-11-25: paso 1.3c-1, pantalla «Usuarios»

- `develop` sincronizado con el remoto antes de empezar (rebase sobre los dos commits de Sonar de devops y push).
- Reglas de cuentas sacadas de las rutas `/users` a casos de uso (`accounts/application/user_management.py`: `ListUsers`, `GetUser`,
  `UpdateUser`, `DeleteUser`, `ChangePassword`); `RegisterUser` acepta `actor` (comprueba el rango y audita). Contrato HTTP igual;
  los tests de `/users` pasan sin tocarlos. Los tres tests de `_ensure_unique_username` se pasaron a `tests/accounts/test_user_management.py`
  y el del 403 de `/auth/register` usa ahora el caso de uso real.
- Puerto `AuditLog` en `shared` (tabla `admin_audit_entries`, sin migración); entra en la misma transacción que el cambio.
- Pantalla «Usuarios» en el menú; `add_mateu(locale="es")`. Probada en Docker con navegador (alta, edición, borrado con
  confirmación) y auditoría comprobada en MySQL; las cuentas de prueba se borraron después.
- Hallazgos: B-118 (rodeado: prefijo en `NavigateTo`), B-119 (botones de Mateu en inglés) y B-120 (`migrations/env.py` sin los
  modelos de `settings`: cuidado con `--autogenerate`).
- 334 tests y 12 contratos.
- Después, B-120 arreglado: `app/bootstrap/models.py` es el registro único de modelos (lo importan `migrations/env.py` y
  `tests/db/conftest.py`); índice `ix_idempotency_records_user_id` declarado en el modelo. `alembic check` sin diferencias
  contra MySQL. 335 tests. Siguiente: 1.3c-2 (vídeos).

## 2026-11-25: borrado del backoffice viejo y renombrado a Cliponomicon Polaris

- Decisión del usuario (hablado con devops): borrar ya el backoffice viejo (React, `backoffice/`) aunque el nuevo aún no tenga
  pantallas de usuarios, vídeos, cola ni auditoría. Se hacen ahora (paso 1.3c, B-117). El router `admin` sigue hasta el 1.10.
- Quitados: carpeta `backoffice/`, servicio `backoffice` de los tres compose, el bloque de `BACKOFFICE_DOMAIN` en Nginx y
  las variables `BACKOFFICE_*` del `.env.example` y del README. El `.env` local del usuario no se toca (preferencia suya).
- Renombrado a «Cliponomicon Polaris»: `APP_NAME`, título de la API, `User-Agent`, contenedores `polaris_*` (el worker sigue
  `jaimito_worker`), red `polaris_network`, valores por defecto de MySQL `polaris` y documentación. Los volúmenes no cambian
  de nombre, así que los datos se conservan; el `.env` del usuario sigue con su base `spidershare` y manda.
- `CHANGELOG.md` no se ha tocado.
- Stack de desarrollo: la primera vez se añadió `ENCRYPTION_KEY` al final del `.env` (sin tocar el resto).
- Siguiente: 1.3c.

## 2026-11-25: fase 1, paso 1.3b (resto de variables al backoffice)

- Plan aprobado por el usuario, con un cambio suyo: tamaño y duración con mínimo y máximo, los dos opcionales (vacío = sin límite).
- Formulario: admite `X | None` (campo vacío), `list[str]` (un valor por línea) y `Enum` (desplegable), en `field_adapter`.
- Secciones nuevas: Sesión, Inicio de sesión OIDC, CORS (`accounts`); Vídeos (`videos`); Subidas, Procesado, Aviso en Discord
  (`media`); Steam y SteamGridDB (`steam`). Claves y client secret, cifrados.
- La infraestructura ya no lee `config.settings` para esto: el `wiring.py` lee la sección en cada `get_*` y pasa los valores.
  CORS: `app/bootstrap/cors.py` lo lee en cada petición. El worker lee Discord y Procesado.
- Contrato HTTP: subida demasiado pequeña (400 con tamaño y límite) y demasiado corta (400) son nuevos; el MIME no admitido
  dice ahora `Video type is not allowed`. OIDC no admite `super_admin` como rol por defecto. Discord sin «URL pública» no envía
  (ya no usa `BACKOFFICE_API_BASE_URL`).
- `config/settings.py` queda con arranque y conexión; `APP_NAME`, `APP_VERSION`, `JWT_ALGORITHM`, `VIDEO_PROCESSING_QUEUE_NAME`
  pasan a constantes; `APP_DEBUG` se borra. `admin` `SAFE_CONFIG_FIELDS` queda en `app_env`, `log_level`, `log_format`.
- Tests: fixture `configure` en `tests/conftest.py`. 300 tests en verde; `lint-imports` 12 contratos y 78 excepciones.
- Docker con MySQL, Redis y navegador: CORS cambia sin reiniciar, la clave de Steam se guarda cifrada, el mínimo de 1 MB
  rechaza un fichero de 2 KB, un tipo no admitido da 400, el worker arranca y lee su configuración.
- Backlog: B-064 hecho; nuevos B-114 (borrar un secreto), B-115 (IP interna en el historial de Git) y B-116 (extensión del
  original con tipos nuevos). Siguiente id libre: B-117.
- Aviso para devops y owners: 30 variables pasan al backoffice y 5 dejan de leerse (lista en el README › Configuración desde el backoffice).
  Hay que meter a mano en el backoffice OIDC, CORS, Steam y Discord tras actualizar.
- Pendiente de commit (1.2, 1.3a y 1.3b).
- Siguiente: 1.4 (`DistributedLock`). Luego cambió: ver la entrada de arriba.

## 2026-11-25: fase 1, paso 1.3a (configuración persistida)

- El usuario eligió partir el 1.3: 1.3a (módulo y pantalla, con un ajuste piloto) y 1.3b (el resto de variables).
- Módulo nuevo `app/modules/settings` (decisión 32): secciones Pydantic en el `public.py` de cada módulo, solo los cambios en
  MySQL con historial, secretos cifrados con `ENCRYPTION_KEY` (Fernet), almacén en memoria por proceso (60 s o al guardar).
  - Migración `b3c5d7e9f1a2`: tablas `setting_values` y `setting_changes` (`changed_at` con microsegundos para ordenar bien).
  - Pantallas generadas por sección: formulario y, aparte, historial de solo lectura con «Restaurar». Solo `super_admin`.
    La identidad del backoffice lleva ahora el claim `sub`.
  - Piloto: `InteractionsSettings.max_reactions_per_user` (1–20, defecto 2). `MAX_VIDEO_REACTIONS_PER_USER` sale del `.env`,
    de `config/settings.py` y de la configuración segura de `admin`. `ReactToVideo` recibe una función y lo lee en cada uso.
    El mensaje de 409 dice el límite.
  - Contrato nuevo `boundary-settings` en `.importlinter` y `settings` en el de capas.
  - Tests: fixture automático `stored_settings` en `tests/conftest.py`; unitarios del almacén y el cifrado, `db` de guardar,
    restaurar y secretos, y de las pantallas con la app completa.
- Comprobado: 271 tests en verde; `lint-imports` 12 contratos y 78 excepciones (ninguna nueva); `ruff` limpio en lo tocado.
  En Docker con MySQL 8.4 y navegador real: migración, cambiar el límite a 3/4 en el backoffice y ver que la API lo aplica
  sin reiniciar, historial y restaurar al valor por defecto.
- Arreglos durante la prueba: tras guardar, `Navigate` salía de `/backoffice` (404); la tabla del historial salía editable.
- Backlog: B-064 avanza; nuevos B-112 (imports que `ruff` ve sin usar, fuera de esta tarea) y B-113 (etiquetas cortadas). Siguiente id libre: B-114.
- Aviso para devops: nueva variable `ENCRYPTION_KEY` (`app generate-key`), secreta y distinta de `SECRET_KEY`; guardarla con los
  backups. Desaparece `MAX_VIDEO_REACTIONS_PER_USER`. La migración se aplica sola al arrancar.
- Pendiente de commit (junto con el 1.2 si el usuario quiere).
- Siguiente: 1.3b.

## 2026-11-25: fase 1, paso 1.2 (base del backoffice con Mateu)

- El usuario instaló el plugin de skills `mateu@mateu` y decidió que todos sus backoffices se hacen con Mateu.
- Prueba en sucio fuera del repo y después la base en el repo (opción A: base ahora, pantallas de lo existente hasta el 1.10):
  - `mateu-ui==3.0.6`; el `Dockerfile` descarga `mateu-vaadin-3.0.6.jar` con checksum sha256 y fija `MATEU_UI`;
  - lo sirve la API bajo `/backoffice` (decisión del usuario: «otra interfaz como la API»);
  - pantallas por módulo en `entrypoints/backoffice.py`; `app/bootstrap/backoffice/` con `shell.py` (menú) y `mount.py`;
  - login propio en `accounts/entrypoints/backoffice_auth.py` (`LoginUser`, solo admin y super_admin) con cookie httpOnly
    del token de acceso (15 min, hasta B-067) y control de `continue`; middleware que pone `request.state.mateu_identity`;
  - primera vista: «Estado de la instancia» en `accounts` (versión, super admin, usuarios); cubre el «estado de la instancia» del 1.1;
  - `open_console_commands` pasa a llamarse `open_accounts_services` y suma `resolve_user_from_access_token`.
- Comprobado: 246 tests en verde, `lint-imports` con 11 contratos y 78 excepciones; en la imagen Docker con navegador real:
  redirección al login sin sesión, error con contraseña mala, entrada correcta, vista pintada y `/health` intacto.
- Backlog: B-090 avanza; nuevos B-110 (login OIDC en el backoffice) y B-111 (prefijos y `/assets` en la raíz). Siguiente id libre: B-112.
- Aviso para devops: imagen +1,3 MB y una descarga de Maven Central al construir; nada cambia en compose ni en variables.
- Pendiente de commit. Mensaje propuesto: `feat: add Mateu backoffice base served by the API under /backoffice`.
- Siguiente: paso 1.3 (configuración persistida, B-064), primera pantalla real.

## 2026-11-25: fase 1, paso 1.1 (comando `app`)

- La fase 0 ya tiene los commits del usuario.
- Comando `app` (B-065 hecho), con `argparse` y sin dependencias nuevas:
  - `app/__main__.py` → `app/bootstrap/cli.py`; la imagen instala `/usr/local/bin/app`;
  - `generate-key`: 32 bytes en base64 apto para URL (compatible con Fernet para el 1.3); no carga `config.settings`, así que funciona sin `.env`;
  - `create-superuser` y `reset-password` en `accounts/entrypoints/cli.py`, con los casos de uso `CreateSuperuser` y `ResetPassword` y `open_console_commands` en `accounts/wiring.py`;
  - puerto nuevo `UserRepository.has_user_with_role`;
  - aviso en el arranque sin `super_admin` (`lifespan` de `app_factory.py`).
- Opción A acordada: `reset-password` aún no revoca tokens (no hay sesiones); apuntado en B-067.
- Se quitaron `seed_super_admin.py`, su paso en los tres compose y `SUPER_ADMIN_*` de `settings.py`, `.env.example` y el README.
- README: sección nueva «Comando app» con las tres órdenes, a petición del usuario.
- Comprobado: 225 tests en verde, `lint-imports` con 11 contratos y 78 excepciones, y en la imagen Docker: `generate-key` sin `.env`,
  aviso al arrancar, alta, segundo alta rechazado, reset y login con la contraseña nueva.
- Aviso para devops: los compose ya no ejecutan la siembra y sobran `SUPER_ADMIN_USERNAME`/`SUPER_ADMIN_PASSWORD`.
- Pendiente de commit. Mensaje propuesto: `feat: add app console command with generate-key, create-superuser and reset-password`.
- Siguiente: paso 1.2 (base del backoffice nuevo con Mateu, B-090).

## 2026-11-24: fase 0 cerrada (estado actual)

- Pasos 0.1 a 0.8 hechos; el detalle de cada uno está en la sección siguiente. Nada tiene commit todavía: el usuario los hará.
  Mensajes propuestos, uno por paso:
  - 0.1 `build: pin direct dependency versions`
  - 0.2 `build: add import-linter contracts for module boundaries`
  - 0.3 `refactor: merge auth and users modules into accounts`
  - 0.4 `refactor: split catalog and interactions modules out of videos`
  - 0.5 `refactor: extract media module from videos and shared`
  - 0.6 `refactor: add shared Actor identity port implemented by accounts`
  - 0.7 `refactor: add unit of work so repositories no longer commit`
  - 0.8 `docs: update architecture, api and agent docs after phase 0`
  - Como están en el mismo árbol de trabajo, separarlos exige `git add` por ficheros; alternativa: un solo commit `refactor: phase 0 reorganization`.
- Estado del código:
  - módulos `accounts`, `videos`, `media`, `catalog`, `interactions`, `steam`, `admin`; `shared` sin dependencias de módulos;
  - identidad con `Actor` en `shared`; unidad de trabajo con `UnitOfWork`;
  - 204 tests `unit or http or db` en verde; `lint-imports` con 11 contratos y 78 excepciones (B-086);
  - el contrato HTTP no cambia; única diferencia del OpenAPI: el enum de roles se llama `Role`.
- Aviso para devops: el comando de tests de la CI pasa a `pytest -m "unit or http or db"` (marcador `db`, paso 0.7).
- 0.8: diagramas de `architecture.md` al día (dependencias generadas de los imports reales, `commit` en los flujos,
  rutas de `media`), tabla de módulo dueño en `api.md`, módulos en `AGENTS.md`. Lo cosmético que quedaba va al backlog (B-108, B-109).
- Hallazgos de la fase 0 pendientes: B-098 a B-109.
- Siguiente: fase 1, paso 1.1 (comando `app`, B-065), según `architecture.md` › Plan de fases.

## 2026-11-16 a 2026-11-24: decisiones de arquitectura de V2

- Se repasaron uno a uno los puntos de «Cosas a decidir» de `.agents/architecture.md` (1–44). Todos están decididos salvo:
  - 41 (MultiPOV) y 42 (modo demo), aplazados a V2.1;
  - el diseño del backoffice, que se separó a `docs/notes/backoffice.md` (incluye el antiguo punto 45).
- Decisiones de alcance amplio:
  - Imagen única con roles `api` y `worker`.
  - Orquestador central (cerebro) que coordina todos los flujos (B-093).
  - Outbox común con relay único por candado.
  - Unidad de trabajo: los repositorios dejan de hacer `commit`.
  - Eventos y órdenes en CloudEvents.
  - Estado de los trabajos en las tablas del orquestador; sin tabla `jobs` ni stream `DEAD`.
  - Redis solo para lo reconstruible, con planes B si cae.
  - Sesiones en MySQL con rotación del refresh token, entregado en cookie `httpOnly` por defecto.
  - Toda la configuración funcional en el backoffice, sin redundancia con el `.env`.
  - Soporte de MySQL, MariaDB y PostgreSQL (B-096), con exportación neutra para mudarse de motor.
  - Corte directo sin compatibilidad con V1 (RQ, variables de entorno antiguas).
- Documentos nuevos: `docs/notes/events.md` (catálogo de eventos y órdenes) y `docs/notes/backoffice.md`.
- Backlog: nuevos B-092 a B-096. Siguiente id libre: B-097.
- Avisos que el usuario pondrá en el changelog de V2:
  - terminar todos los procesos y apagar antes de actualizar (decisión 22);
  - guardar los valores actuales del `.env` para meterlos a mano en el backoffice (decisión 32c; inventario en B-064).
- La documentación ya está en commits del usuario (`0229ac1`, `ee0c71b`).
- Fase 0, paso 0.1 hecho: dependencias directas fijadas, 187 tests en verde con Python 3.12 instalando desde cero. Pendiente de commit.
- Fase 0, paso 0.2 hecho:
  - import-linter 2.17 con 9 normas y 72 excepciones (B-086);
  - 27 `__init__.py` vacíos añadidos en `app/`, porque sin ellos import-linter no veía las carpetas;
  - `lint-imports` pasa, un import prohibido de prueba lo hace fallar, y 187 tests en verde.
  - Pendiente de commit.
- Fase 0, paso 0.3 hecho:
  - `auth` y `users` unidos en `app/modules/accounts/` con `git mv`; las rutas pasan a `auth_routes.py`/`user_routes.py` y los schemas a `auth_schemas.py`/`user_schemas.py`;
  - `users/application/user_service.py` (vacío) borrado;
  - `get_user_repository` vive ahora en `accounts/wiring.py`;
  - tests en `tests/accounts/`.
  - Comprobado: 63 rutas idénticas a las de antes, 187 tests en verde y `lint-imports` con 58 excepciones, ninguna nueva.
  - La documentación de fondo (diagramas, `api.md`) se pone al día en el 0.8.
  - Pendiente de commit.
- Fase 0, paso 0.4 hecho:
  - nuevos módulos `catalog` e `interactions`, sacados de `videos`;
  - puerto nuevo `InteractionRepository` con los métodos de favoritos y reacciones que estaban en `VideoRepository`;
  - en los tests, `FakeInteractionRepository` comparte estado con `FakeVideoRepository`, y `conftest.py` lo conecta solo en los tests HTTP;
  - los tests siguen en `tests/videos/` y `tests/http/`; separarlos por módulo se puede hacer en el 0.8.
  - Comprobado: OpenAPI idéntico al del commit anterior, 187 tests en verde y `lint-imports` con 79 excepciones (58 de antes + 21 destapadas, marcadas `B-086 0.4`).
  - Hallazgos apuntados: B-098, B-099 y B-100.
  - Pendiente de commit.
- Fase 0, paso 0.5 hecho:
  - nuevo módulo `media`: puertos de almacenamiento, FFmpeg y cola; `ProcessVideo`; tablas de variantes y errores de procesado; rutas de ficheros y reintento; aviso a Discord (provisional);
  - `shared/infrastructure/providers/storage/` y `discord_webhook.py` salen de `shared`; `shared` ya no depende de ningún módulo;
  - opción A acordada: las columnas de procesado siguen en `videos` y las escribe `MediaProcessingRepository` (hallazgo B-101);
  - `app/workers/video_processing.py` se queda en su sitio (el comando de los compose y el nombre del trabajo RQ no cambian) y usa `media`;
  - en los tests, `FakeMediaProcessingRepository` comparte estado con `FakeVideoRepository`, conectado en `conftest.py`;
  - también se corrigió el espaciado entre funciones en los ficheros movidos en 0.4 y 0.5.
  - Comprobado: OpenAPI idéntico, mismas 14 tablas, el worker carga solo sus mappers, 187 tests en verde y `lint-imports` con 11 contratos y 96 excepciones (34 nuevas marcadas `B-086 0.5`).
  - El diagrama de dependencias de `architecture.md` se rehace en el 0.8.
  - Hallazgos apuntados: B-101 y B-102.
  - Pendiente de commit.
  - Corrección hecha en el 0.6: al sacar `get_video_model` en el 0.5 quedó en mitad de `videos/infrastructure/repository.py` y los métodos privados de detrás (`_list_conditions`, `_replace_*_assignments`…) quedaron anidados dentro. Los tests no lo vieron porque usan dobles; lo detectó una prueba con SQLite. Movida al final del fichero y revisado con un script que no queda ningún método con `self` anidado ni se ha perdido ningún método respecto al commit anterior.
- Fase 0, paso 0.6 hecho:
  - `Actor(id, role)`, `Role` y la regla de rangos en `app/shared/domain/actor.py`; `UserRole` queda como alias (B-103);
  - puerto de identidad en `app/shared/wiring.py`: `get_current_actor`, `get_optional_current_actor`, `require_admin_actor`, `require_super_admin_actor`, y los esquemas OAuth2 (también los usa `accounts`);
  - `accounts` lo implementa con `get_current_actor_from_user`, y `app.bootstrap` lo conecta con `app.dependency_overrides`;
  - `videos`, `media`, `catalog` e `interactions` usan `Actor` en rutas, casos de uso y reglas de permisos; `accounts` y `admin` siguen con `User`;
  - las variables siguen llamándose `current_user` aunque ahora sean un `Actor`; renombrarlas a `current_actor` es cosmético y puede ir en el 0.8;
  - al subir un clip el dueño sale del clip guardado (el repositorio real ya lo carga); `FakeVideoRepository.owners` lo simula;
  - tests nuevos en `tests/shared/test_actor.py`.
  - Comprobado:
    - 194 tests en verde (187 + 7);
    - con la app real y SQLite, 16 peticiones de 401/403/200 dan lo mismo que el commit anterior (código, texto y `WWW-Authenticate`);
    - `lint-imports` con 11 contratos y 78 excepciones.
  - Única diferencia en el OpenAPI: el esquema del enum de roles se llama `Role` en vez de `UserRole`; los valores y los JSON no cambian, y el backoffice no lo usa (sus tipos son manuales).
  - Hallazgos apuntados: B-103 y B-104.
  - Pendiente de commit.
- Fase 0, paso 0.7 hecho (unidad de trabajo):
  - puerto `UnitOfWork` y `SqlAlchemyUnitOfWork` en `shared`; `get_unit_of_work` en `shared/wiring.py`; `flush_changes` sustituye a los `commit` de los repositorios;
  - guardan los casos de uso (`StoreSteamGame`, `FavoriteVideo`, `ReactToVideo`, `RegisterUser`, `LoginUser`, `OidcLogin`, `UploadVideo`, `UpdateVideo`, `DeleteVideo`, `ProcessVideo`) y, sin caso de uso, las rutas de categorías, tags, usuarios, reintento y la compensación de la subida; `admin` con el cambio mínimo;
  - `OidcLogin` mantiene dos `commit` (tras crear o refrescar, y tras el último acceso) para no cambiar el comportamiento con usuarios inactivos;
  - `UploadVideo` hace `rollback` antes de borrar el fichero si falla;
  - marcador nuevo `db` y `tests/db/` (SQLite en fichero temporal, claves foráneas activadas); `FakeUnitOfWork` en `tests/fakes.py` y en `conftest.py`.
  - **Aviso para devops:** el comando de la CI pasa a `pytest -m "unit or http or db"`.
  - Comprobado:
    - 204 tests en verde (194 + 8 `db` + 2 HTTP); los `db` detectan un `commit` dentro de un repositorio y un caso de uso sin `commit` (probado metiendo esos errores a propósito);
    - un script confirma que toda escritura de repositorio fuera de los repositorios va seguida de un `commit` (encontró la compensación de la subida, ya corregida);
    - con la app real y SQLite, 23 peticiones de escritura (registro, login, tags, categorías, subida, subida fallida, cola caída, edición, favoritos, reacción, reintento, borrados) dan las mismas respuestas y el mismo estado final de tablas que el commit anterior;
    - OpenAPI igual que tras el 0.6; `lint-imports` con 11 contratos y 78 excepciones.
  - Hallazgos apuntados: B-105, B-106 y B-107.
  - Pendiente de commit.

### Siguientes pasos sugeridos

- El plan de fases (0, 1 y 2) está aprobado en `architecture.md` › Plan de fases hacia V2.
- El usuario dará la señal para empezar la fase 0 (sin Mateu), por el paso 0.1 (fijar versiones).
- El backoffice va con Mateu, solo para administración pero con las funciones comunes. Sus fases están en `docs/notes/backoffice.md`.

## 2026-11-16: migración de repositorio, documentación y proceso de planificación

- El proyecto se movió de GitHub al repositorio GitLab `cliponomicon/polaris`; `origin` apunta allí.
  Ramas `main` y `develop` subidas. Se trabaja sobre `develop`.
- Se leyó el código completo y se creó la documentación de agentes. El punto de entrada es `AGENTS.md`
  y el resto vive en `.agents/`: arquitectura, API, desarrollo, personas y backlog.
  Es genérica para cualquier LLM y no tiene ficheros propios de ningún proveedor.
- `TODO.md` se migró a `.agents/backlog.md` con ids `B-NNN`, junto con los hallazgos de esta sesión:
  CI obsoleta, datos de red en `.env.example`, tokens OIDC en la URL, desfase del README, etc.
  Se marcaron como hechos los elementos ya implementados (JSON logging, `/admin/config` y Discord).
- Proceso acordado: el trabajo sale del backlog y se planifica en la conversación con la persona
  `architect`. Se implementa tras la aprobación del usuario. No se guardan planes ni decisiones en ficheros.
  Todo es local, sin issues de GitLab y sin agrupar por versión.
- Se incorporó al backlog la parte de backend de los requisitos de Cliponomicon V2 (B-064 a B-085).
  También se marcaron como sustituidas las mejoras antiguas que V2 deja obsoletas.
- Dirección acordada:
  - Monolito modular orientado a eventos, con outbox y bus detrás de un puerto, que permita desacoplar módulos en el futuro.
  - Objetivo de aprendizaje y divulgación de arquitectura.
  - Cada owner despliega su instancia (plug and play).
  - Broker: NATS JetStream. RQ se retira cuanto antes (B-089).
  - Supervisor de workers con autoescalado mediante procesos dentro del contenedor.
  - El bus de eventos entra en el bloque de bases, junto al worker con varios tipos de trabajo (B-066, B-086 a B-089).
- Tests: 187 `unit or http` en verde (Python 3.12).
- Pendiente: hacer commit de `AGENTS.md`, `.agents/`, el borrado de `TODO.md` y el cambio en `.dockerignore`.

### Siguientes pasos sugeridos

- Primeros candidatos: B-001 (CI GitLab), B-002 (`.env.example`), B-003 (tokens OIDC), B-035 (README).
