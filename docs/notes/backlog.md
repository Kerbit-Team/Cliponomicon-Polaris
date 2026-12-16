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
- Última limpieza: 2026-12-16. Un `B-NNN` que cita el código o una nota y no está aquí es uno cerrado; su texto sale con
  `git log -p -S'B-NNN' -- docs/notes/backlog.md`.
- Las ideas nuevas se añaden al final de su prioridad con el siguiente id libre.

Siguiente id libre: **B-142**

Requisitos de V2 sin trabajo de backend o sin definir, que no se apuntan aquí: RF-01 (SSO, ya hecho),
RF-07 (server meshing, de momento solo una idea), RF-10 (página del clip, solo frontend), RNF-05 (OmniPOV, sin definir),
RNF-08 (tamaño de cards, solo frontend).

## Prioridad alta

Anteriores a V2:

- [ ] B-005 [API] Auditoría de importación SteamGridDB: registrar actor, `steam_appid`, `steamgriddb_game_id`, thumbnails encontrados y resultado.
- [ ] B-008 [API] Contrato de subida bulk: decidir límite por lote, respuesta parcial o todo-o-nada, idempotencia por lote y errores por índice.
- [ ] B-012 [WORKER] Eventos del procesado: `media.processing.started`, `completed` y `failed` están en el catálogo como «por definir» y no se emiten. Definirlos con los datos de ffprobe (duración, ancho, alto, relación de aspecto, número de variantes y tamaño de salida).
- [ ] B-013 [WORKER] Tipos de error normalizados: hoy `error_type` guarda el nombre de la excepción (`RuntimeError`, `OriginalMissingError`…). Pasar a una lista fija (`ffprobe_failed`, `ffmpeg_failed`, `storage_missing`, `repository_error` y `unknown`) para filtrar en el backoffice.
- [ ] B-014 [BACKOFFICE] Timeline en el detalle de vídeo: subida, procesado (inicio, fin o fallo), reintentos y borrado, en orden. Hoy solo salen el estado y el último error; los pasos están en «Flujos».

## Prioridad media

V2, interacciones y funcionalidades con pocas dependencias:

- [ ] B-103 [ARQ] Hallazgo de 0.6: `UserRole` es otro nombre de `Role` (`accounts/domain/user.py`). Renombrar a `Role` en `accounts` y en los tests, y quitar el alias. En el OpenAPI el enum ya se llama `Role`.
- [ ] B-108 [MEJORA] Pendiente de la fase 0: en `videos`, `media`, `catalog` e `interactions` las variables siguen llamándose `current_user` aunque ahora son un `Actor`. Renombrarlas a `current_actor` (cosmético, sin cambio de contrato).
- [ ] B-109 [TESTS] Pendiente de la fase 0: los tests de los módulos siguen mezclados en `tests/http/`, `tests/videos/` (p. ej. `test_video_transcoder.py`, que es de `media`) y `tests/shared/` (`test_steam_client_helpers.py`). Repartirlos en carpetas por módulo, como `tests/accounts/`.
- [ ] B-110 [BACKOFFICE] Login del backoffice con OIDC: hoy `/backoffice/login` solo admite cuentas locales. Reutilizar el flujo de `/auth/oidc` para que acabe dejando la cookie del backoffice.
- [ ] B-111 [HALLAZGO][MATEU][BACKOFFICE] Backoffice detrás de un prefijo: Mateu sirve sus ficheros en `/assets` y la subida en `/mateu/v3/upload`, en la raíz. Con `APP_ROOT_PATH` o un proxy que añada prefijo (p. ej. `/api` en el dominio del backoffice viejo) habría que probar `public_base_path`/`forwarded_prefix_trusted` de `add_mateu`. En el dominio de la API (`/` → api) funciona.
- [ ] B-114 [BACKOFFICE] Borrar un ajuste secreto: hoy un secreto vacío significa «no cambiar», así que solo se puede reemplazar. Añadir una acción «Quitar» (vuelve al valor por defecto, queda en el historial) o restaurar desde el historial un cambio anterior a la primera escritura.
- [ ] B-121 [HALLAZGO][MATEU][BACKOFFICE] Mateu 3.0.6 marca las acciones `@list_toolbar_button` de un listado por capacidades con `bubble: true`; el cliente web las pasa a un componente padre que no existe y el clic se pierde sin petición. `MateuTest` no lo detecta. Rodeado con `keep_bulk_actions_local` en `app/bootstrap/backoffice/mount.py` (test en `tests/http/test_videos_backoffice.py`). Sigue igual en 3.0.25. Quitarlo cuando Mateu lo arregle; avisar al autor.
- [ ] B-122 [HALLAZGO][MATEU] En un listado `Navigable`, los métodos `@button`/`@toolbar` de la clase de detalle no salen: el detalle solo muestra «Back to list». No hay forma de poner una acción sobre un registro en su detalle (p. ej. «Reprocesar» un vídeo). Aquí se rodeó con `@list_toolbar_button` sobre filas marcadas. Propuesta: que el detalle pinte los botones de su clase y los despache con el id, como hace Java.
- [ ] B-123 [HALLAZGO][MATEU] `MateuTest` no reproduce la lógica del cliente web: pulsa una acción aunque venga con `bubble: true` sin padre que la recoja (B-121), así que los tests pasan y en el navegador falla. Propuesta: que `MateuTest` avise o falle cuando una acción burbujea y ningún componente la reclama.
- [ ] B-127 [CONFIG] Señal de recarga de ajustes por NATS (decisión 32d): al guardar una sección, mandar `cliponomicon.signals.settings.<sección>` con `EventBus.signal` y que cada proceso invalide esa sección de `settings_store`. Hoy solo hay el plan B (recarga cada 60 s en los otros procesos). Ya hay bus (1.5b).
- [ ] B-072 [API][V2 RNF-06] Sugerencias de tags:
  - Tabla con quién sugiere, propietario destinatario, clip y tag propuesto.
  - El propietario acepta o rechaza; en ambos casos se elimina la sugerencia.
  - Al aceptar se reutiliza el tag por nombre o se crea, comparando sin mayúsculas ni espacios exteriores.
  - Validación por regex pendiente.
- [ ] B-075 [API][V2 RF-06.1] Reacciones con emoji libre. El contrato ya admite texto o emoji y el máximo por usuario se configura en el backoffice. Falta:
  - comprobar si `reaction_type` de 32 caracteres basta para emoji compuestos;
  - comprobar que cada motor distingue dos emoji diferentes en la restricción única (la colación).
- [ ] B-076 [API][V2 RNF-03/RF-11] Imágenes de categorías. Buscar juegos, ver sus imágenes e importar con las elegidas ya funciona, pero solo se guarda la URL. Falta:
  - descargar las elegidas al storage;
  - cambiarlas o refrescarlas en una categoría que ya existe, desde SteamGridDB;
  - subir una imagen propia (las columnas BLOB existen pero no se rellenan);
  - concretar los tipos de imagen.
- [ ] B-137 [API] Comprobar la tarjeta de `/share/{id}` en Discord (miniatura y vídeo que se reproduce) cuando haya entorno de desarrollo con dominio público. El webhook ya se probó (2026-11-29); con `localhost` Discord solo muestra el enlace. Con `app discord-probe <clip>`.

Anteriores a V2:

- [ ] B-017 [API] Auditoría que falta: crear categoría, importar categoría de Steam (el detalle, en B-005) y editar un vídeo. Borrar, reprocesar y cambiar la miniatura ya la dejan.
- [ ] B-018 [API] Errores HTTP unificados: payload con `code`, `detail`, `request_id` y `metadata`.
- [ ] B-020 [API] Trazabilidad de SteamGridDB: guardar `steamgriddb_asset_id`, score y autor de los grids elegidos.
- [ ] B-024 [API] Contadores de reproducciones y descargas por clip. Las reproducciones con sesión ya se cuentan por usuario (B-070); faltan las anónimas, que no dejan registro, y las descargas.
- [ ] B-026 [WORKER] Progreso: publicar el progreso aproximado en Redis (`video:processing:{video_id}:progress`) y persistir los puntos de control importantes.
- [ ] B-027 [WORKER] Número de intento: `video_processing_errors.attempt` es «el último más uno» del clip. La orden `media.clip.process` ya lleva el intento real del flujo: guardarlo.
- [ ] B-028 [WORKER] Limpieza periódica de huérfanos: carpetas de vídeo sin fila en la base y temporales que deje un worker caído. Los temporales de un procesado normal ya se borran, y el borrado de un clip se reintenta en su flujo. Se apoya en las tareas programadas.
- [ ] B-029 [BACKOFFICE] Tarjetas de salud en «Estado»: subidas y fallos de las últimas 24 h y tiempo medio de procesado. La cola y los fallidos ya están.
- [ ] B-031 [BACKOFFICE] Más filtros en «Vídeos»: categoría, tag, propietario, fechas y duración. El de estado ya está.
- [ ] B-032 [BACKOFFICE] Pantalla de gestión de categorías: source, appid, thumbnails, número de vídeos y acciones de refresco.
- [ ] B-035 [DOCS] README al día: `tag_ids` en vez de `tags` en los filtros de `GET /videos`; activación del venv en Linux (hoy solo Windows); repasar «Endpoints» o remitir a `docs/notes/api.md`; y en «Pendiente Conocido», quitar lo hecho (Discord, visualizaciones) o remitir aquí.
- [ ] B-036 [DOCS] CHANGELOG: añadir la 1.2.0 con lo hecho desde la 1.1.0 (OIDC, refresh tokens, backoffice, tags, ordenación, Discord, etc.).
- [ ] B-038 [AUTH] Rol por grupo OIDC: hoy `OIDC_ADMIN_GROUP` solo se aplica al crear la cuenta. Decidido (decisión 44):
  - opción del backoffice «Cliponomicon» (por defecto, solo al crear) o «el proveedor» (en cada login);
  - el superusuario nunca baja de rol automáticamente;
  - bajar de rol revoca las sesiones.
- [ ] B-040 [INFRA] Entrega de vídeo por Nginx: usar `X-Accel-Redirect` en vez de `FileResponse` desde Uvicorn en producción. Debe respetar las ACL (B-068) y los enlaces temporales (B-069).
- [ ] B-131 [TESTS] Tests dentro de Docker para que `./run check` ejecute lo mismo en cualquier equipo y en la CI. Hoy usa el `.venv` local; `./run engines` ya pasa los de base de datos en contenedores.
- [ ] B-132 [INFRA] Fijar ruff en `requirements/dev.txt` (hoy `./run` usa el ruff del equipo, 0.14.4, si no está en `.venv`) y, si se quiere, su configuración en el repo. Es una dependencia nueva: se acuerda antes.
- [ ] B-133 [DOCS] El flujo 1 (servicios) de `docs/notes/architecture.md` no dibuja que la API también usa NATS (señales, modo mantenimiento) y Redis (caché de la ACL). El flujo 2 ya está al día.
- [ ] B-135 [PERF] Caché en Redis de «usuario activo»: hoy cada petición autenticada lee el usuario en MySQL para comprobar que existe y está activo. Decidido en el 1.9 seguir con MySQL (2026-11-28); se retoma si esa lectura pesa.
- [ ] B-141 [API] Purga de claves de idempotencia: los registros de `idempotency_records` no se borran nunca. Decidir cuántos días se guardan y borrarlos con una tarea programada, como las sesiones cerradas.

## Prioridad baja

V2, las más pesadas o con más decisiones abiertas:

- [ ] B-097 [INFRA] Fichero de bloqueo de dependencias: generar con `uv` un lock con todas las dependencias (también las transitivas), para instalaciones idénticas al 100 %. Hoy solo se fijan las dependencias directas en `requirements/*.txt` (paso 0.1).
- [ ] B-095 [SEC] Grupos de usuarios como sujeto de las ACL. Hoy no hacen falta. El modelo de reglas (sujeto = tipo + id, decisión 27a) ya lo permite; los grupos se gestionarían como una entidad más, desde la gestión de entidades del backoffice.
- [ ] B-094 [OBS] Trazas con OpenTelemetry: gráficos de tiempos por paso (API → outbox → NATS → orquestador → worker). Opcional, para no añadir piezas a la instalación del owner por defecto. Parte del `correlationid` ya decidido (decisión 14).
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
- [ ] B-048 [BACKOFFICE] Aviso de Discord en el detalle de vídeo: el resultado (enviado, fallido u omitido, con su motivo) ya se guarda en `notifications`; falta enseñarlo.
- [ ] B-051 [TESTS] Test del flujo completo con el webhook caído: el clip sigue `ready`. El registro del aviso fallido ya tiene test (`tests/notifications/test_notices.py`).
- [ ] B-052 [DOCS] Cómo seguir una petición o un clip por `request_id` (`correlationid`) entre logs, outbox y flujos. El catálogo de eventos ya está en [events.md](events.md).
- [ ] B-053 [DOCS] Playbook de incidencias: NATS o Redis caídos, fallo de FFmpeg, original que falta, subida con 413, SteamGridDB con 401 o 404.
- [ ] B-058 [API] Asociación opcional entre vídeos y juegos de Steam (`steam_games`).
- [ ] B-059 [API] Subida por chunks, por si los límites actuales de fichero o proxy se quedan cortos.
- [ ] B-060 [TESTS] Test de punta a punta con base de datos y NATS reales y el worker ejecutando FFmpeg. Hoy hay tests con cada uno por separado (`./run engines`, `tests/integration/`), y FFmpeg va con dobles.
- [ ] B-063 [SEC] Revisión de seguridad completa con `docs/rules/security.md`: subidas, permisos y CORS.
