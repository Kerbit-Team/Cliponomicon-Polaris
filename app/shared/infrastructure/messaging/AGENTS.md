# mensajería — notas

Eventos de dominio, outbox, bus NATS JetStream, relay y ejecutor de trabajos. Decisiones 8 a 19
de [decisions.md](../../../../docs/notes/decisions.md); el catálogo de eventos y órdenes, en
[events.md](../../../../docs/notes/events.md). Los puertos viven en `app/shared/domain/`
(`events.py`, `messaging.py`, `jobs.py`) y los adaptadores aquí.

## Eventos y outbox (paso 1.5a)

- `app/shared/domain/events.py`:
  - `DomainEvent`: base Pydantic; cada evento declara `event_type`, `module` y `data_version`, y sus campos son el `data`.
    Los eventos de un módulo van en su `domain/events.py` y se exportan en su `public.py`.
  - `Envelope`: sobre CloudEvents 1.0 con `dataversion`, `correlationid`, `causationid` y `actorid` (decisión 9).
  - `RecordsEvents`: mixin de entidad con `record_event` y `pull_events`. Los eventos viven en la instancia, no en un campo
    de la dataclass, así que no cuentan en `==` ni se copian.
- Unidad de trabajo (decisión 12): el caso de uso llama a `unit_of_work.track(entidad)`; en `commit()`,
  `SqlAlchemyUnitOfWork` recoge los eventos, los envuelve y los escribe en `outbox` en la misma transacción. Si el commit
  falla, los eventos vuelven a la entidad.
- De dónde salen los datos del sobre (`app/shared/infrastructure/messaging/context.py`, decisión 14):
  - `correlationid`: el del mensaje que se está consumiendo (`handling_message`), o el `request_id` de la petición, o uno nuevo;
  - `causationid`: el id del mensaje que se está consumiendo, o nada;
  - `actorid`: el usuario de la petición. Desde el 1.5d sale de `RequestUser` (`app/shared/infrastructure/logging.py`): el
    middleware abre uno por petición (`open_request_user`) y lo rellenan `set_user_id` y compañía, que llama la autenticación
    (y `backoffice_actor()` mediante `remember_actor`). Es un objeto compartido porque FastAPI ejecuta las dependencias y
    rutas síncronas en otro hilo con una copia del contexto; el filtro de logs lee de él lo mismo (B-126). Fuera de una
    petición no hay actor.
- Tablas de `shared` (migración `bd3b6d9e417e`):
  - `outbox`: `sequence` (orden de publicación; un número porque las fechas de MySQL no tienen fracciones), `message_id`,
    `module`, `message_type`, `subject`, `envelope` (JSON), `created_at`, `published_at`, `attempts` y `last_error`;
  - `processed_messages` (decisión 13): clave `consumer` + `message_id`. `SqlAlchemyProcessedMessages.first_time` lo apunta en
    la sesión del consumidor; si dos procesos lo apuntan a la vez, la clave rechaza el segundo y el reintento lo salta.
- Eventos emitidos: `videos.clip.created` (`UploadVideo`) y `videos.clip.deleted` (`DeleteVideo` y la compensación de la
  subida cuando falla la cola). Aún nadie los publica ni consume (1.5c y 1.6).

## Ejecutor de trabajos (paso 1.6b)

- `app/shared/infrastructure/messaging/jobs.py`, `JobRunner`; lo ejecutan los procesos hijo del supervisor (servicio
  `supervisor` del compose de desarrollo); `app worker jobs`, para depurar. Pueden correr varios: comparten el consumidor
  duradero `jobs` de la cola `JOBS` y cada uno toma un trabajo cada vez.
- Por cada orden: busca su manejador (las rutas de cada módulo, reunidas en `app/bootstrap/messaging.py`), valida los
  datos y la ejecuta. Mientras dura, avisa a NATS de que sigue con ella (`in_progress`) cada «Aviso de trabajo en marcha»
  (Mensajería, 30 s); el consumidor se crea con un `ack_wait` del triple. Al orquestador le avisa aparte, con
  `worker.job.running` en el outbox, cada tercio de «Orquestación › Sin respuesta» (20 min por defecto; B-080), para
  que no dé por muerto un paso largo.
- Resultado: escribe `worker.job.succeeded` o `worker.job.failed` en el outbox, junto con la nota en `processed_messages`,
  y después confirma la orden. No reintenta: los reintentos los decide el orquestador. Orden sin manejador o con datos
  no válidos: fallo permanente, sin ejecutar nada.
- Si el proceso muere a mitad, NATS vuelve a entregar la orden; si ya había apuntado el resultado, solo la confirma. Si
  muere entre el manejador y el resultado, el trabajo se repite (por eso los manejadores deben poder repetirse).
- El orquestador y el ejecutor también avisan al relay al escribir en el outbox, como la API, así que un flujo no
  espera a la revisión periódica del relay en cada salto.

## Relay del outbox (paso 1.5c)

- `OutboxRelay` (`app/shared/infrastructure/messaging/relay.py`):
  - publica las filas sin publicar por orden de `sequence`, de 100 en 100, y marca cada una (`published_at`, `attempts`)
    justo después de que NATS la confirme. Si el relay muere entre medias, la fila sale otra vez y NATS descarta la repetición
    por su id;
  - si una fila falla, apunta `attempts` y `last_error` y para la ronda ahí, para no adelantarla; la siguiente ronda la reintenta;
  - mientras publica un mensaje, `request_id` de los logs es su `correlationid` (decisión 14);
  - purga cada hora las filas publicadas y las de `processed_messages` más viejas que sus días (0 = nunca); las no publicadas
    nunca se borran solas (decisión 11c).
- Una sola instancia activa: la que tiene el candado `outbox-relay` (`DistributedLock`). Las demás esperan y lo piden cada
  `poll_seconds`; si la activa muere, MySQL suelta el candado y otra toma el relevo. Si la activa pierde el candado
  (`is_held()` falso), vuelve a esperar.
- Se despierta con el aviso `outbox` (`cliponomicon.signals.outbox`): `SqlAlchemyUnitOfWork` llama a
  `notify_outbox_written()` tras un commit con eventos, y `create_app` instala como aviso `signal_relay`
  (`app/bootstrap/messaging.py`). Sin aviso (otro proceso, NATS caído), revisa cada `poll_seconds`.
- Ajustes, sección «Mensajería» (`MessagingSettings` en `app/bootstrap/messaging.py`, porque `shared` no puede leer ajustes):
  revisión del outbox (5 s), días de mensajes publicados (7), días de mensajes procesados (14), días de eventos en NATS (7) y
  tamaños máximos de `EVENTS` y `JOBS` (1024 MB). `relay_config()` los traduce a `RelayConfig` en cada ronda; si cambian los
  límites, el relay actualiza los streams.
- Proceso: `app worker relay` (`app/bootstrap/worker_cli.py`), para depurar; en el stack corre como hilo del
  supervisor (servicio `supervisor`). Para con SIGTERM o Ctrl+C.

## Bus de eventos (paso 1.5b)

- Puerto `EventBus` en `app/shared/domain/messaging.py`:
  - `ensure_streams(StreamLimits)`: crea `EVENTS` y `JOBS` o actualiza sus límites;
  - `publish(subject, envelope)`: lanza `PublishError` si el bus no lo confirma; un `envelope.id` repetido dentro de la
    ventana de duplicados se ignora;
  - `fetch(consumer, subject_filter)`: mensajes de un consumidor duradero (se crea la primera vez); cada `BusMessage`
    se confirma con `ack()` o se devuelve con `retry(delay)`;
  - `signal(name)` y `wait_for_signal(name, timeout)`: avisos ligeros fuera de los streams; si nadie escucha se pierden,
    así que solo sirven para adelantar algo que también revisa cada cierto tiempo (el relay).
- Streams (decisión 10): `EVENTS` (`cliponomicon.events.>`, por tiempo, 7 días por defecto; cada consumidor lee todo) y
  `JOBS` (`cliponomicon.jobs.>`, cola de trabajo: un consumidor por trabajo, se borra al confirmarlo). En disco, 1 réplica,
  deduplicación de 2 minutos y tope de tamaño. `StreamLimits` lo pasa quien arranca el bus: el relay, con los valores de la
  sección «Mensajería».
- Adaptador `JetStreamEventBus` (`app/shared/infrastructure/messaging/jetstream.py`, `nats-py`):
  - `nats-py` es asyncio y la app síncrona: el adaptador tiene su propio bucle en un hilo y una conexión por proceso;
  - la conexión se abre al primer uso; la primera tiene un plazo (≈3 s) para fallar rápido si NATS no está, y una vez abierta
    se reconecta sola;
  - un mensaje que no es un sobre válido se descarta (`term`) y se registra.
- `get_event_bus()` en `app/shared/wiring.py` (uno por proceso). Variable `NATS_URL` (por defecto `nats://nats:4222`).
- Lo usan el relay (publicar, streams, esperar el aviso) y la API (mandar el aviso). `signal()` no espera ni lanza
  errores, para que una petición nunca dependa de NATS.
- Contrato común en `tests/shared/bus_contract.py`, probado con `FakeEventBus` y con NATS real
  (`tests/integration/test_nats_event_bus.py`, variable `NATS_INTEGRATION_URL`).
- `purge(stream)` vacía un stream y deja sus consumidores: `app restore` vacía `JOBS` y `EVENTS` tras cargar la base
  (B-080). `with_jetstream(work)` presta la conexión y el bucle del bus a otro adaptador de NATS del proceso.

## Modo mantenimiento (B-080)

- Puerto `MaintenanceSwitch` (`app/shared/domain/maintenance.py`) y adaptador `NatsMaintenanceSwitch`
  (`app/shared/infrastructure/maintenance.py`): la marca es la clave `state` del bucket JetStream `maintenance`, con la
  hora y el motivo; no puede vivir en la base, porque una restauración la sustituye. Sin bucket o sin clave, no hay
  mantenimiento. La ponen y quitan `app maintenance` y `app restore` (`app/bootstrap/restore_cli.py`).
- `MaintenanceWatch` responde desde memoria: la primera pregunta de cada proceso lee la marca en el momento y un hilo la
  vuelve a leer cada 2 s. Una marca que no se puede leer cuenta como apagada (respuesta del 2026-12-08). Se usa con
  `maintenance_on()` de `app/shared/wiring.py`.
- Con la marca puesta, el `JobRunner` no pide trabajos, el orquestador no hace rondas (sigue con su candado), el relay
  no publica y el supervisor ni escala ni anota su latido (todos reciben `paused`). La API responde 503 con
  `MaintenanceMiddleware` (`app/bootstrap/maintenance.py`), por dentro de CORS; lee `app.state.maintenance_on`, que los
  tests cambian.

## Pendiente

- Señal de recarga de ajustes por NATS (B-127).
