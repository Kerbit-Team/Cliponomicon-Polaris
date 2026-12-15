# Decisiones de V2

Decisiones abiertas para el cambio de arquitectura y para V2. Al cerrar una, se anota aquí la decisión
(o se quita de la lista) y se actualiza el backlog.

### Ya decididas (referencia)

- Monolito modular orientado a eventos, preparado para extraer servicios en el futuro.
- Broker: NATS JetStream. RQ se retira.
- Redis se mantiene como almacenamiento volátil, para que lo efímero no acabe en MySQL.
- Escalado del worker: procesos dentro de su contenedor, gestionados por un supervisor.
- Cada owner despliega su instancia: plug and play, sin intervención de devops.
- **(1) Límites entre módulos:**
  - Cada módulo expone una API pública en `app/modules/<modulo>/public.py`. Desde fuera solo se importa eso; `domain`, `application`, `infrastructure` y las tablas son privados.
  - El paso siguiente natural será comunicar más por eventos y, si llega a hacer falta, un API manager o gateway. Por ahora no.
  - Identidad de la petición: un `Actor` común (id, rol) en `shared`. Las rutas lo obtienen con una única dependencia (`get_current_actor` y variantes por rol). `auth` la implementa detrás de un puerto.
    Hoy el `Actor` sale de validar el JWT en local. Con un gateway futuro, se cambia el adaptador para que lo lea de la identidad que reenvíe el gateway, sin tocar las rutas.
  - `users` es dueño de los datos del usuario; `auth`, de las credenciales y los tokens, y usa `users.public`. Así se rompe el ciclo `auth ↔ users`.
  - `shared` solo contiene lo genérico: db, logging, eventos, configuración y `Actor`. El almacenamiento y el transcodificador de vídeo pasan al módulo `media`; Discord, más adelante, a un módulo de notificaciones.
- **(2) Propiedad de las tablas, estricta:**
  - Cada módulo es el único que lee y escribe sus tablas. No hay joins ni consultas SQL entre tablas de módulos distintos.
  - Si un módulo necesita datos de otro, se los pide a su `public.py` o mantiene una copia propia actualizada con eventos (p. ej. `user.updated`).
- **(4) Mapa de módulos de V2:**

  | Módulo | Contenido | Origen | V2 |
  | --- | --- | --- | --- |
  | `accounts` | Usuarios, perfil, avatar, roles, credenciales, login local y OIDC, tokens, sesiones, fusión de cuentas | `auth` + `users` | RNF-01, RNF-10, RNF-12 (primer superusuario) |
  | `access` | ACL y enlaces temporales | nuevo | RF-03, RF-12 |
  | `videos` | El clip como entidad: título, descripción, propietario, estado | `videos` | RF-10 |
  | `media` | Ficheros, variantes, miniaturas, procesado con FFmpeg, separación de audio | `videos` + `shared/providers/storage` | RNF-11, parte de RF-04 |
  | `catalog` | Categorías, tags, sugerencias de tags, importación de SteamGridDB | `videos` | RF-11, RNF-03, RNF-06 |
  | `interactions` | Favoritos, reacciones, vistos, comentarios | `videos` | RF-02, RF-06 |
  | `clippers` | Perfil de clipeador: proyección construida con eventos de `videos` y `catalog` | nuevo | RF-05 |
  | `discovery` | Carrusel diario y, más adelante, popularidad | nuevo | RNF-07 |
  | `multipov` | Composiciones MultiPOV | nuevo | RF-04 |
  | `notifications` | Webhooks de Discord, SMTP, embeds | `shared/providers` | RNF-09 |
  | `backups` | Copias de seguridad, importación y exportación | nuevo | RF-08, RF-09 |
  | `settings` | Configuración editable y modo demo | nuevo | RNF-12, RNF-04 |
  | `steam` | Integración con Steam Web API | `steam` | — |

  - Plataforma (en `shared`, no son módulos de negocio): bus de eventos y outbox, cola de trabajos y supervisor, base de datos, logging y `Actor`.
  - `admin` desaparece con el backoffice metadata-driven.
  - Dirección de dependencias: `accounts` es la base y no depende de ningún módulo de negocio. `clippers` y `discovery` son proyecciones que dependen de otros y de las que nadie depende.
- **(5) Síncrono y asíncrono:**
  - La API sigue síncrona (rutas `def`, SQLAlchemy síncrono, PyMySQL). No habla con NATS: solo escribe en el outbox dentro de su transacción.
  - Las piezas de mensajería son asíncronas (`nats-py`): relay del outbox, supervisor y bucle de los consumidores. El trabajo pesado o síncrono se ejecuta en procesos hijo (FFmpeg) o en hilos (repositorios síncronos).
  - Pasar la API a async queda para más adelante (B-091), cuando haya un motivo medible.
- **(6) Versionado de la API: corte único, sin prefijo.**
  - Las rutas actuales se cambian directamente para V2.
  - Frontend y backend se despliegan siempre juntos: la pipeline de devops genera un único compose, y el público solo despliega esa imagen conjunta. No se mantiene una versión antigua de la API.
  - Consecuencia: durante el desarrollo de V2, `develop` deja de ser compatible con el frontend actual. Los cambios de contrato se coordinan con el equipo de frontend y se reflejan en `docs/notes/api.md` y en OpenAPI.
- **(7) Procesos y despliegue:**
  - Una sola imagen con dos roles de aplicación, que se eligen con el comando de arranque:
    - `api`: solo FastAPI.
    - `worker`: el supervisor, que dentro arranca el relay del outbox, el scheduler, los consumidores de eventos y los procesos de procesamiento.
  - Servicios de infraestructura: `nats`, `redis`, `mysql`.
  - Controles contra la saturación en el supervisor:
    - el tope de procesos concurrentes se calcula a partir de los núcleos disponibles (p. ej. núcleos − 1) y es ajustable en la configuración;
    - el consumidor de JetStream solo pide los trabajos que caben (`max_ack_pending`), y el resto espera persistido en la cola;
    - los procesos de procesamiento arrancan con prioridad baja (`nice`);
    - los hilos de FFmpeg están limitados por proceso.
  - Límites de CPU y memoria del contenedor `worker`: el backend documenta los valores recomendados y devops los aplica.
  - Para escalar más allá de una máquina, se lanzan más contenedores `worker` en otras máquinas contra el mismo NATS, sin cambiar código.
  - El compose final lo monta devops en su pipeline. El backend mantiene `docker-compose.dev.yml` para desarrollar.
- **Configuración orientada al backoffice:** todo parámetro funcional u operativo nuevo (límites, retenciones, topes, integraciones) se diseña para guardarse en la configuración persistida (B-064) y editarse desde el backoffice, no fijado en el `.env`. En el `.env` solo queda lo necesario para arrancar y conectar: `DATABASE_URL`, `NATS_URL`, `REDIS_URL`, `SECRET_KEY`, `ENCRYPTION_KEY`. Hasta que exista B-064, los parámetros nuevos llevan un valor por defecto en código.
- **Orquestación central (cerebro):**
  - Un orquestador coordina todos los flujos entre módulos. Los módulos no reaccionan directamente a los eventos de otros módulos.
    - Cada módulo emite sus eventos (hechos) y ejecuta las órdenes que recibe.
    - El orquestador escucha los eventos, decide el siguiente paso y envía órdenes o trabajos.
  - Los flujos se definen en código, uno por proceso: subida y procesado, borrado, backups, etc.
  - El estado de cada flujo en curso (paso actual, reintentos, error) se guarda en MySQL y se puede consultar y relanzar desde el backoffice.
  - Corre dentro del rol `worker`. Solo hay una instancia activa cada vez, elegida por candado; si su worker muere, otro toma el relevo.
  - Solo puede importar el `public.py` de cada módulo (eventos y órdenes), igual que el resto.
  - El backoffice ofrece una vista de control: outbox, streams, trabajos muertos y flujos en curso.
  - Los eventos pendientes de publicar siguen en el outbox de MySQL, no en el orquestador ni en Redis, para mantener la atomicidad con los datos.
- **Motores de base de datos soportados:** MySQL, MariaDB y PostgreSQL.
  - Lo específico de cada motor va detrás de puertos con un adaptador por motor: `DatabaseBackupTool` (decisión 38b) y `DistributedLock` (decisión 11b).
  - Las migraciones de Alembic se escriben portables, sin construcciones propias de un solo motor.
  - Se cuidan las diferencias de colación y mayúsculas, el soporte de emoji (`utf8mb4` en MySQL y MariaDB) y los tipos JSON.
  - Los tests de integración se ejecutan contra los tres motores. El backend deja los comandos y devops lo integra en Jenkins.
  - Para mudarse de motor se usa la exportación e importación en formato neutro de RF-09 (decisión 39), no los volcados nativos.
  - Tarea: B-096, hecha el 2026-12-15 con MySQL 8.4, MariaDB 11.8 y PostgreSQL 17: los nombres y las búsquedas ignoran mayúsculas y acentos en los tres, una sola imagen lleva los programas de copias, y los tests se lanzan con `./run engines`.
- **Backoffice:** el router `admin` actual desaparecerá. El backoffice pasará a una SPA genérica *metadata-driven*, al estilo de Mateu: el backend describe vistas, formularios y acciones como metadatos, y la SPA los pinta. El diseño (pantallas, vistas y contrato de metadatos) se hace aparte, en `docs/notes/backoffice.md`.

### Arquitectura general

1. ~~Límites entre módulos.~~ Decidido (ver arriba). Queda por concretar el contenido de cada `public.py` al implementar B-086, y la caché en Redis de «usuario activo» quedó decidida en el punto 24.
2. ~~Propiedad de las tablas.~~ Decidido: estricta (ver arriba).
3. ~~Control de límites.~~ Decidido: import-linter, activado desde el principio. Lo que hoy se incumple va a una lista de excepciones, cada una ligada al backlog. Se arregla según vaya saliendo y la lista solo puede encogerse. Es la **primera prioridad** del trabajo.
4. ~~Módulos nuevos de V2.~~ Decidido: mapa de módulos (ver arriba).
5. ~~Sync o async.~~ Decidido: API síncrona y mensajería asíncrona; la API async, más adelante (ver arriba).
6. ~~Versionado de la API.~~ Decidido: corte único sin prefijo; frontend y backend se despliegan siempre juntos (ver arriba).
7. ~~Estructura de despliegue.~~ Decidido: imagen única con roles `api` y `worker` y controles de saturación (ver arriba). Los compose de producción los construye devops; los de este repo se borraron el 2026-11-27 (B-092).

### Eventos y mensajería

8. ~~Catálogo de eventos.~~ Decidido: nombres `<módulo>.<entidad>.<verbo en pasado>`, subject `cliponomicon.events.<nombre>`, versión dentro del mensaje, clases Pydantic exportadas en `public.py`, catálogo en `docs/notes/events.md` con la primera iteración.
9. ~~Formato común.~~ Decidido: CloudEvents 1.0 con extensiones `dataversion`, `correlationid`, `causationid` y `actorid`. Cada evento lleva los datos que necesitan sus consumidores, no solo ids. Versionado: preferir cambios compatibles (añadir campos opcionales); si algo rompe, se sube `dataversion` y conviven como mucho la versión actual y la anterior, con un conversor que se borra cuando caducan los eventos antiguos. Detalle en `docs/notes/events.md`.
10. ~~Streams y subjects de JetStream.~~ Decidido:
    - `EVENTS` (`cliponomicon.events.>`): retención por tiempo, 7 días; cada consumidor lee todos los eventos.
    - `JOBS` (`cliponomicon.jobs.>`): cola de trabajo; el mensaje se borra al confirmarse.
    - ~~`DEAD` (`cliponomicon.dead.>`): trabajos agotados, 30 días.~~ Retirado en la decisión 19: los muertos viven en las tablas del orquestador.
    - Para los streams: almacenamiento en disco, 1 réplica, deduplicación de 2 minutos por id y tope de tamaño.
    - Retenciones y topes configurables desde el backoffice; el worker los aplica a los streams cuando cambian.
11. ~~Outbox.~~ Decidido:
    - (11a) Una sola tabla `outbox` común en `shared`, con una columna que indica el módulo que escribió cada fila. Los módulos escriben a través del puerto del bus, nunca directamente.
    - (11b) Relay en el rol `worker`:
      - tras el commit, la API manda un aviso ligero por NATS y el relay publica al momento;
      - además, el relay revisa la tabla cada 5 s, configurable, por si se pierde algún aviso;
      - solo hay un relay activo cada vez, elegido con un candado de base de datos detrás del puerto `DistributedLock` (`GET_LOCK` en MySQL y MariaDB, `pg_advisory_lock` en PostgreSQL), que se libera solo si su worker muere, para mantener el orden;
      - publica en orden de creación.
    - (11c) Las filas publicadas se borran pasados N días, configurable desde el backoffice; 0 = no se borran nunca. Las no publicadas no se borran solas.
12. ~~Origen de los eventos.~~ Decidido:
    - Las entidades de dominio registran sus eventos en una lista interna ("cosas que me han pasado") cuando cambia su estado.
    - Una unidad de trabajo agrupa todo lo que hace un caso de uso en una sola transacción. Al confirmar, recoge los eventos de las entidades tocadas y los escribe en el `outbox` en esa misma transacción.
    - Los repositorios dejan de hacer `commit` por su cuenta; solo confirma la unidad de trabajo. Hoy hacen `commit` en casi cada método (`videos`, `users`, `steam`, idempotencia).
    - Se descarta que el repositorio emita eventos al guardar, porque no conoce la intención del cambio.
13. ~~Idempotencia de consumidores.~~ Decidido:
    - Siempre hay una tabla común `processed_messages` (consumidor, id del mensaje, fecha) en `shared`.
    - El consumidor apunta el id del mensaje dentro de la misma unidad de trabajo que su efecto. Si el id ya está, ignora el mensaje.
    - Además, cuando sea fácil, las acciones se diseñan para que repetirlas no cambie nada (p. ej. marcar como listo).
    - La purga de la tabla se configura desde el backoffice, como el outbox: N días, 0 = nunca.
14. ~~Correlación y trazas.~~ Decidido:
    - Cada acción que empieza (petición HTTP o tarea programada) recibe un número de seguimiento (`correlationid`). Si viene de HTTP, es su `request_id`.
    - El código común (unidad de trabajo, relay y bus) copia ese número automáticamente a cada evento, orden y trabajo derivado. `causationid` apunta al mensaje anterior.
    - El worker, el relay y el orquestador lo meten en los contextvars de logging, igual que hoy la API, así que cada línea de log lo lleva.
    - El orquestador guarda el número en el estado de cada flujo, y el backoffice lo muestra para buscarlo en los logs.
    - OpenTelemetry queda para más adelante (B-094).
15. ~~Logs, `worker_events` y auditoría.~~ Decidido:
    - Se deja de escribir a mano en `worker_events`. La actividad del backoffice sale del estado de los flujos del orquestador y de los eventos.
    - Lo que no es un flujo (arranque o parada del worker, cambios de escala del supervisor) se emite como eventos `worker.*`.
    - La tabla `worker_events` se borra cuando la nueva vista funcione, no antes. Borrada el 2026-12-15 (B-134).
    - La auditoría ("quién hizo qué") se decide en el bloque de seguridad; el `actorid` de cada evento ya da la base.
    - (2026-12-09) La auditoría se queda en la transacción del caso de uso, no como consumidor de eventos: la entrada y
      el cambio se guardan juntos o ninguno, y un consumidor podría perderla o escribirla tarde.

### Trabajos, worker y supervisor

16. ~~Modelo de trabajo.~~ Decidido:
    - Un trabajo es un paso de un flujo del orquestador. Un trabajo suelto (p. ej. un backup programado) es un flujo de un solo paso.
    - La fuente de verdad del estado (esperando, en marcha, terminado, fallido, reintentos, error) son las tablas de flujos y pasos del orquestador en MySQL. No hay una tabla `jobs` aparte.
    - JetStream (`JOBS`) solo reparte los trabajos entre workers. El backoffice consulta MySQL.
17. ~~Enum `JobType` y su versionado.~~ Decidido:
    - No hay un enum central en `shared`. Cada módulo declara sus tipos de trabajo (órdenes) en su `public.py`.
    - Cada tipo tiene una clase Pydantic con sus datos; las órdenes con datos inválidos se rechazan antes de ejecutarse.
    - Las órdenes usan el mismo formato CloudEvents que los eventos, con subject `cliponomicon.jobs.<módulo>.<acción>` (p. ej. `jobs.media.process`).
    - Mismas reglas de versionado que los eventos.
    - Catálogo en `docs/notes/events.md`, sección «Órdenes y trabajos».
    - Diferencia: un evento dice qué ha pasado y lo puede consumir cualquiera; una orden dice qué hacer y tiene un único destinatario.
18. ~~Reintentos.~~ Decidido:
    - Worker caído o colgado: JetStream redistribuye el trabajo cuando vence `ack_wait`. En los trabajos largos, el worker llama a `in_progress()` cada 30 s ("sigo con ello") para que no se lo quiten.
    - El worker responde con un error:
      - si es temporal, el orquestador reintenta con esperas crecientes;
      - si es permanente, no reintenta y marca el paso como fallido al momento.
      - Cada módulo clasifica sus errores (p. ej. en `media`, fichero corrupto = permanente).
    - El orquestador lleva la cuenta de intentos en la tabla de pasos y decide el siguiente intento. Al agotarlos, el paso pasa a muerto (punto 19).
    - Valores por defecto, editables en el backoffice: 3 intentos, esperas de 1, 5 y 15 min, y aviso «sigo con ello» cada 30 s.
19. ~~Cola de mensajes muertos.~~ Decidido:
    - No hay stream `DEAD`: se retira de la decisión 10.
    - Un trabajo muerto es un paso marcado como «muerto» en las tablas del orquestador, con su error y sus intentos.
    - En el backoffice: lista de muertos con «Reintentar» (el orquestador relanza desde ese paso) y «Descartar» (se cierra).
    - Purga a los N días (30 por defecto; 0 = nunca).
20. ~~Supervisor.~~ Decidido (valores por defecto, editables en el backoffice):
    - Escalado:
      - añade un proceso si hay trabajos pendientes en el consumidor de `JOBS` y no ha llegado al máximo;
      - quita uno tras 2 min sin trabajo;
      - no añade si la memoria supera el 85 %;
      - espera 15 s entre cambios (histéresis).
    - Mínimo 1 proceso; máximo núcleos − 1.
    - Cada hijo es un proceso separado (`multiprocessing`, arranque `spawn`) que ejecuta un trabajo cada vez y lanza FFmpeg con `subprocess`.
    - Si un hijo muere, el supervisor lo sustituye. Su trabajo vuelve por `ack_wait` (decisión 18).
    - Apagado ordenado:
      1. deja de pedir trabajos;
      2. espera a los que están en curso, hasta 5 min;
      3. devuelve a la cola (`nak`) los que no terminen.
21. ~~Scheduler.~~ Decidido:
    - El scheduler vive dentro del orquestador. Al vencer una programación, el orquestador arranca un flujo normal (p. ej. backup), con estado, reintentos y muertos visibles en el backoffice.
    - Como solo hay un orquestador activo (candado), no hay ejecuciones dobles aunque haya varios workers.
    - Las programaciones se guardan en formato cron. En el backoffice se editan con opciones sencillas ("cada día a las…", "cada N horas"), sin escribir cron a mano.
    - Cada tarea programada tiene en el backoffice la opción de qué hacer si se perdió su hora (worker apagado):
      - «lanzar al iniciar» (por defecto): se ejecuta una sola vez al arrancar, aunque se perdieran varias;
      - «saltar»: espera a la próxima hora.
22. ~~Transición desde RQ.~~ Decidido: corte directo sin compatibilidad con V1.
    - La versión nueva no recupera trabajos de RQ ni flujos de V1, y no tiene código de transición.
    - Antes de actualizar, el owner debe dejar terminar todos los procesos y apagar el servidor. El usuario lo avisará en el changelog.
    - Se elimina la reconciliación de clips `pending` al arrancar del worker actual.
23. ~~Backoffice de cola.~~ Decidido: datos y acciones que expone el backend para operar. La presentación se decide en `docs/notes/backoffice.md`.
    - Flujos en curso: paso actual, intentos y número de seguimiento, con el detalle de todos sus pasos.
    - Muertos: error e intentos, con las acciones «Reintentar» y «Descartar» (decisión 19).
    - Estado de colas: trabajos pendientes en `JOBS`, filas pendientes en el outbox y procesos activos por worker.
    - Tareas programadas: próxima ejecución, última ejecución y su resultado, con la acción «Lanzar ahora».
    - Acción «Cancelar» de un flujo en curso.
    - No se ofrece vaciar la cola entera de golpe.

### Redis (almacenamiento volátil)

24. ~~Qué va a Redis.~~ Decidido:
    - Contenido:
      - caché del carrusel;
      - progreso del procesado;
      - contadores de rate limiting;
      - cachés de comprobaciones frecuentes, como «usuario activo» (pendiente del punto 1) y, más adelante, decisiones de ACL.
    - Nunca va a Redis nada que no se pueda reconstruir: datos, outbox y estado de flujos van en MySQL.
    - Claves: `cliponomicon:<módulo>:<qué>:<id>`. Cada módulo solo toca sus claves.
    - Toda clave lleva TTL obligatorio.
25. ~~Sesiones y refresh tokens.~~ Decidido:
    - Hoy el refresh token es un JWT sin estado (`accounts/infrastructure/jwt_service.py`) que no se puede revocar.
    - Sesiones en MySQL, en una tabla de `accounts`: usuario, dispositivo/user agent, creación, último uso, caducidad y revocación.
    - El refresh token lleva el id de su sesión; al renovar se comprueba en la tabla que la sesión sigue abierta.
    - Rotación:
      - cada renovación entrega un refresh token nuevo e invalida el anterior;
      - si se reutiliza uno viejo, se revoca la sesión entera (detección de robo).
    - El access token sigue sin estado y dura poco (15 min por defecto). La expulsión inmediata la cubre la comprobación de «usuario activo» cacheada en Redis.
    - Permite listar y cerrar sesiones por usuario y trasladarlas en la fusión de cuentas (RNF-01).
26. ~~Qué pasa si Redis se pierde.~~ Decidido: la aplicación sigue funcionando con planes B (degradación controlada).
    - Carrusel: se calcula en el momento.
    - «Usuario activo» y otras cachés: se consulta MySQL.
    - Progreso del procesado: no se muestra; el procesado continúa.
    - Rate limiting: deja de aplicarse mientras Redis no está (fail-open).
    - Cada uso de un plan B se registra en los logs, y el estado de Redis forma parte de los datos de operación del backoffice.

### Seguridad y acceso (V2)

27. ~~Modelo de ACL.~~ Decidido (27a, 27b y 27c):
    - (27a) Decidido:
      - Una regla es: sujeto + permitir/bloquear + acción + alcance (instancia, categoría, tag o clip).
      - Sujetos: usuario concreto, anónimos (sin sesión) y registrados (con sesión).
      - El sujeto se guarda como tipo + id, para poder añadir más tipos sin cambiar las tablas (p. ej. grupos, B-095).
      - Acciones: ver (aparecer en listados, abrir y reproducir), descargar, interactuar (comentar, reaccionar, favorito) e insertar (embeber en Discord y otros sitios; añadida en la decisión 43).
      - El propietario del clip y los admins siempre pueden todo sobre él.
      - `is_registered_only` pasa a ser la regla «anónimos no pueden ver este clip».
    - (27b) Decidido: evaluación en listados.
      - `videos` pide a `access` (por su `public.py`) los filtros del actor: categorías bloqueadas, tags bloqueados, clips bloqueados y clips permitidos expresamente (estos ganan a los bloqueos de categoría o tag).
      - `videos` aplica esos filtros en su propia consulta SQL, con lo que la paginación queda correcta.
      - La respuesta se cachea en Redis; el plan B es volver a preguntar a `access`.
      - Para un clip concreto (detalle, ficheros, interacciones), `access` responde sí/no a «¿puede este actor hacer esta acción sobre este clip?».
      - La lógica de precedencia vive solo en `access` y se cubre con tests de todas las combinaciones.
    - (27c) Decidido: caché de decisiones.
      - Al cambiar cualquier regla, `access` borra todas las respuestas cacheadas.
      - Además, cada respuesta caduca a los 5 min (TTL de seguridad).
28. ~~Enlaces temporales.~~ Decidido:
    - (28a) Código aleatorio corto, URL-safe, de unos 22 caracteres (~128 bits), generado con `secrets`. Se descartan los secuenciales (adivinables) y los UUID (largos).
    - (28b) Funcionamiento:
      - `access` valida el código: que exista, no haya caducado y no esté revocado.
      - El enlace concede solo ese clip, con la ACL del enlace, que prevalece sobre la del clip.
      - Las peticiones de ficheros (`/stream`, `/download`, `/thumbnail`) llevan también el código y se validan de nuevo; la entrega sigue con `X-Accel-Redirect`.
      - Un enlace inválido, caducado o revocado devuelve un error genérico, sin revelar si el clip existe.
29. ~~Transporte de tokens OIDC (B-003).~~ Decidido: código de un solo uso.
    - El callback redirige al frontend solo con un código aleatorio (`?code=…`), válido una vez y durante 1 min.
    - El frontend lo canjea por POST y recibe los tokens en el cuerpo de la respuesta, nunca en la URL.
    - El código se guarda (hasheado) en la tabla de sesiones de la decisión 25. La sesión nace en estado «esperando canje» y pasa a activa al canjearse; no depende de Redis.
30. ~~«Recuérdame».~~ Decidido (30a y 30b):
    - (30a) Duraciones, todas editables en el backoffice (por defecto):
      - access token: 15 min, con y sin la casilla;
      - sin «Recuérdame»: la sesión dura hasta cerrar el navegador, con un máximo de 12 h;
      - con «Recuérdame»: 30 días desde el último uso; cada rotación renueva la caducidad;
      - tope absoluto de 90 días desde el login en cualquier caso.
    - (30b) Almacenamiento en el cliente. Opción de configuración «modo de entrega del refresh token», para cubrir cualquier despliegue de los owners:
      - `cookie` (por defecto):
        - refresh token en cookie `httpOnly`, `Secure`, `SameSite=Strict`, con `Path` limitado a `/auth/refresh`;
        - sin «Recuérdame», cookie de sesión (sin fecha); con «Recuérdame», persistente;
        - el access token va en el cuerpo de la respuesta y el cliente lo guarda solo en memoria;
        - vale para frontend y API en el mismo dominio o en subdominios del mismo dominio, con el dominio de la cookie y CORS configurables.
      - `body`: el refresh token va en el cuerpo de la respuesta (como hoy). Solo para frontend y API en dominios distintos. Se documenta como menos segura.
      - El backoffice actual (`localStorage`) se adapta en su diseño aparte (`docs/notes/backoffice.md`).
31. ~~Primer superusuario.~~ Decidido:
    - Comando `app create-superuser`:
      - pide usuario y contraseña (dos veces, sin eco) y no guarda nada en ficheros;
      - modo no interactivo con `--username` y `--password-stdin`, para scripts.
    - Si no existe ningún superusuario, la aplicación arranca igualmente y avisa en los logs en cada arranque y en el estado de la instancia. No falla, para evitar el bucle de reinicios en Docker.
    - Se eliminan `SUPER_ADMIN_USERNAME`/`SUPER_ADMIN_PASSWORD` y la siembra automática (`app/bootstrap/seed_super_admin.py`).
    - Comando `app reset-password <usuario>` para recuperar el acceso:
      - pide la contraseña nueva dos veces, sin eco;
      - revoca todas las sesiones del usuario (decisión 25);
      - lo registra en los logs.
      - Requiere acceso a la máquina y a Docker, así que no da poderes nuevos a quien ya controla la instalación.

### Configuración (V2 RNF-12)

32. ~~Esquema de la configuración persistida.~~ Decidido (32a, 32b, 32c y 32d):
    - (32a) Decidido:
      - Cada módulo declara su sección de configuración en su `public.py`, como una clase Pydantic con tipos, valores por defecto y límites. Los valores inválidos se rechazan con un mensaje claro.
      - El backoffice puede usar la definición de cada sección como metadatos para pintar el formulario.
      - Los valores por defecto viven en el código; en MySQL (tabla del módulo `settings`) solo se guarda lo que el owner cambia, con quién y cuándo.
      - Se guarda el historial de cambios para ver valores anteriores y volver atrás.
    - (32b) Decidido: secretos (SMTP, webhook de Discord, claves de SteamGridDB y OIDC…).
      - Se cifran en MySQL con una llave aparte, `ENCRYPTION_KEY` (variable de entorno nueva), distinta de `SECRET_KEY` para poder rotar cada una sin romper la otra.
      - Comando `app generate-key` para crear la llave.
      - En el backoffice son de solo escritura: se ven como `••••••` y solo se pueden reemplazar, nunca leer.
      - Nunca salen en logs ni en exportaciones (RF-09). En backups (RF-08) van cifrados.
      - Se documenta para el owner: perder la `ENCRYPTION_KEY` obliga a reescribir los secretos; hay que guardarla junto a los backups.
    - (32c) Precedencia, decidido: sin redundancia.
      - Lo que se configura en el backoffice no existe en el `.env`. Las variables antiguas se eliminan de `config/settings.py` y de `.env.example`, y si siguen en el `.env` de un owner simplemente se ignoran.
      - No hay compatibilidad con V1.
      - El usuario avisará en el changelog de que, antes de actualizar, cada owner guarde sus valores actuales para meterlos a mano en el backoffice.
      - Inventario de variables en B-064.
    - (32d) Recarga en caliente, decidido:
      - Cada proceso (API, worker, hijos del supervisor) mantiene la configuración en memoria. Las lecturas del código no tocan MySQL.
      - Se recarga desde MySQL:
        - al arrancar;
        - al recibir una señal por NATS core (`cliponomicon.signals.settings.<módulo>`), releyendo solo esa sección;
        - cada 60 s como plan B.
      - La señal es técnica y va directa a todos los procesos, sin pasar por el orquestador.
      - La mayoría de cambios se aplican al momento. Los que afectan a un trabajo en curso (p. ej. hilos de FFmpeg) se aplican en el siguiente trabajo.

### Funcionalidad de V2 con decisiones pendientes

33. ~~Vistos (RF-02).~~ Decidido:
    - El visto lo dispara el frontend con una llamada explícita al empezar la reproducción. No se usa `/stream`, porque no lleva autenticación y llega en peticiones parciales.
    - Rutas:
      - `POST /videos/{id}/views`: registra la visualización con origen y dispositivo;
      - `PUT /videos/{id}/seen` y `DELETE /videos/{id}/seen`: marcado y desmarcado manual;
      - `POST /videos/seen`: marcado masivo, con una lista de ids o «todos».
    - Los listados incluyen `seen` y `seen_at` solo para usuarios autenticados.
    - Contrato a entregar al equipo de frontend.
34. ~~Comentarios (RF-06.2).~~ Decidido:
    - Quién puede comentar lo decide la ACL (acción «interactuar»).
    - El autor puede editar y borrar sus comentarios.
    - El propietario del clip puede borrar cualquier comentario de su clip, pero no editarlo.
    - Los admins pueden borrar cualquier comentario, pero no editarlo.
    - Nadie edita comentarios ajenos.
    - Las ediciones se marcan como «editado» con fecha.
    - Borrado lógico: el comentario se muestra como «comentario eliminado», sin texto, y se registra quién lo borró.
35. ~~Clipeadores (RF-05).~~ Decidido:
    - Si hay empate en la categoría estrella, gana la del clip más reciente del clipeador.
    - Al borrar su último clip, el perfil no se elimina: se oculta del listado, con contador a 0 y categoría estrella vacía, y reaparece solo al subir otro clip.
    - Si se borra el clip estrella, queda vacío hasta que el usuario elija otro; no se reasigna automáticamente.
36. ~~Miniatura (RNF-11).~~ Decidido:
    - Instante en segundos con decimales (`at_seconds`), validado entre 0 y la duración del vídeo.
    - Rutas (propietario y admins):
      - `PUT /videos/{id}/thumbnail` con `{"at_seconds": …}` o con una imagen subida;
      - `DELETE /videos/{id}/thumbnail` para volver a la de por defecto.
    - Imágenes subidas: JPEG, PNG o WebP, con tamaño máximo configurable. El worker las normaliza a un formato y tamaño estándar, lo que elimina los metadatos (EXIF/GPS) y el contenido extraño.
    - La miniatura anterior se mantiene hasta que la nueva esté lista.
    - Instante por defecto: 0 s (primer fotograma, como pide V2), configurable en el backoffice.
    - Son trabajos nuevos del worker (`jobs.media.thumbnail.extract` y `jobs.media.thumbnail.normalize`), coordinados por el orquestador en un flujo «cambio de miniatura». Están en `docs/notes/events.md`.
37. ~~Carrusel (RNF-07).~~ Decidido:
    - La selección diaria es completamente aleatoria entre los clips completamente públicos, sin semilla.
    - Con menos de 5 clips públicos se muestran los que haya (0–4), sin repetir. Con 0, la lista sale vacía.
    - Si se pierde Redis, se recalcula con una selección nueva; se acepta que cambie a mitad del día.
    - Al leer el carrusel se filtran los clips que ya no son completamente públicos o se han borrado. No se recalcula hasta el día siguiente.
38. ~~Backups (RF-08).~~ Decidido (38a, 38b y 38c):
    - (38a) Decidido:
      - Configuración independiente por tipo:
        - base de datos: diaria y 14 copias por defecto;
        - vídeos: semanal y 4 copias por defecto.
      - Cada tipo es una tarea programada (decisión 21).
      - Vídeos incrementales: la primera copia es completa y las siguientes copian solo lo nuevo y registran lo borrado.
      - Destinos: lista de destinos con nombre y carpeta, gestionada en el backoffice. Cada carpeta debe estar montada en el contenedor `worker`, lo que se documenta para el owner y para devops.
      - Cada tipo elige su destino y puede cambiarlo cuando quiera. Al cambiar de destino, la primera copia de vídeos en el nuevo es completa, para que cada destino sea autosuficiente.
      - Registro de copias en MySQL:
        - tipo, fecha, destino y ruta exacta;
        - tamaño y checksum;
        - estado;
        - la copia emparejada del otro tipo.
      - Se puede restaurar cualquier copia registrada, esté en el destino que esté, y retomar un destino antiguo.
    - (38b) Decidido: formatos.
      - Base de datos: volcado nativo del motor, comprimido, detrás de un puerto `DatabaseBackupTool` con un adaptador por motor (p. ej. `mysqldump` o `mariadb-dump` → `.sql.gz`; `pg_dump` para PostgreSQL). El adaptador se elige según el motor configurado. Se hace en caliente, sin bloquear, y los secretos van cifrados (32b).
      - Vídeos: ficheros normales, sin comprimir ni empaquetar, con la misma estructura de carpetas, más un `manifest.json` por copia (ficheros, checksums y, en las incrementales, los borrados).
      - Destinos remotos (S3, SFTP): más adelante. Por ahora se usan carpetas montadas.
    - (38c) Decidido: restauración por comando, no desde el backoffice.
      - El backoffice lista las copias y muestra el comando exacto para restaurar cada una.
      - Comando `app restore <copia>`: la copia se indica por ruta (2026-12-08: sin id del registro, para que sirva igual sin la base y haya un solo camino). Con la ruta se lee el `manifest.json`, lo que sirve si se ha perdido la base de datos.
      - Pasos:
        1. modo mantenimiento (la API responde «en mantenimiento» y los workers no cogen trabajos);
        2. verificar checksums y abortar antes de tocar nada si fallan;
        3. restaurar la base de datos con el adaptador del motor;
        4. restaurar los vídeos (completa más incrementales en orden);
        5. aplicar migraciones si la copia es de una versión anterior;
        6. salir de mantenimiento.
      - Pide confirmación escribiendo el nombre de la instancia.
39. ~~Importación y exportación (RF-09).~~ Decidido:
    - Formato neutro: JSON Lines comprimido por tabla, con un manifest y la versión del esquema. Sirve también para mudarse de motor (B-096).
    - Cada módulo exporta e importa lo suyo desde su `public.py`.
    - Componentes:
      - Usuarios: cuentas, roles y hashes de contraseña.
      - Catálogo: categorías, tags y juegos de Steam.
      - Clips: metadatos y asignaciones, sin los ficheros de vídeo.
      - Interacciones: favoritos, reacciones, comentarios y vistos.
      - Acceso: reglas ACL y enlaces temporales.
      - Configuración: sin secretos.
    - Nunca se exporta:
      - lo técnico o temporal: sesiones, outbox, `processed_messages`, flujos y registro de backups;
      - las proyecciones, como `clippers`, que se reconstruyen.
    - Dependencias:
      - Al exportar, el backoffice propone marcar las partes necesarias, que se pueden desmarcar.
      - Al importar, el orden se resuelve automáticamente.
    - Reglas al importar:
      - si un elemento ya existe (mismo UUID), se salta;
      - un clip sin propietario queda como «Anónimo»;
      - las categorías o tags inexistentes se quitan del clip;
      - las interacciones de usuarios o clips inexistentes se saltan.
      - Al terminar se genera un informe con lo importado, lo saltado y lo quitado.
40. ~~Fusión de cuentas (RNF-01).~~ Decidido:
    - Clips, comentarios y enlaces temporales: se reasignan a la cuenta superviviente.
    - Favoritos duplicados: se conserva uno.
    - Vistos duplicados: se conserva uno, con la primera fecha de visualización y la última.
    - Reacciones: unión sin repetir emoji. Si se supera el máximo por usuario y clip, se quedan las más recientes.
    - Reglas ACL en conflicto: gana el bloqueo. El comparador del backoffice avisa de los choques antes de confirmar.
    - Clip estrella: el de la superviviente o, si no tiene, el de la otra.
    - Ejecución:
      - `accounts` emite `accounts.users.merged` (superviviente y eliminada);
      - el orquestador ordena a cada módulo (`videos`, `interactions`, `access`, `clippers`…) reasignar lo suyo con sus reglas;
      - es un flujo visible y reintentable.
41. **MultiPOV (RF-04).** Aplazado a V2.1, a debatir más adelante. Propuesta de partida, no decidida:
    - preferencia por usuario («siempre», «con mi aprobación» o «nunca»), con «con mi aprobación» por defecto;
    - hace falta poder ver el clip para usarlo, y el dueño puede ver dónde se usa y retirarlo;
    - el orquestador coordina las aprobaciones;
    - render con `jobs.multipov.render`.
42. **Modo demo (RNF-04).** Aplazado a V2.1. Antes de definir qué se limita, hay que decidir el uso: escaparate público con reinicio de datos, instancia de pruebas para un owner o ambos.
43. ~~Discord (RNF-09).~~ Decidido:
    - `GET /share/{id}` (backend) devuelve un HTML mínimo con etiquetas Open Graph (`og:title`, `og:image`, `og:video` con mp4 directo) y redirige a las personas a la página del clip en el frontend.
    - El vídeo se entrega con `X-Accel-Redirect` solo si el clip lo pueden ver los anónimos y tiene permitida la acción «insertar». Si no, la tarjeta es genérica («Clip privado»), sin revelar el título.
    - Se añade la acción «insertar» a la ACL (amplía la decisión 27a).
    - Primero, una prueba real con Discord para confirmar la reproducción, los límites y los formatos, antes de construirlo entero.
44. ~~Rol por grupo OIDC (B-038).~~ Decidido:
    - Opción del backoffice «quién decide el rol de las cuentas SSO»:
      - «Cliponomicon» (por defecto): el grupo solo se aplica al crear la cuenta, y después el rol se gestiona a mano;
      - «el proveedor»: se recalcula en cada login.
    - Al superusuario nunca se le baja el rol automáticamente.
    - Si un login baja el rol de alguien, se revocan sus sesiones.

### Backoffice

45. ~~Contrato de metadatos del backoffice.~~ Se diseña aparte, en `docs/notes/backoffice.md`, junto con las pantallas y vistas. Aquí solo se decide qué datos y acciones expone el backend.
