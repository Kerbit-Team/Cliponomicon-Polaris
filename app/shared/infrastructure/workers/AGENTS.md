# rol worker — notas

El supervisor del rol `worker` (`app worker`): arranca relay y orquestador en hilos, mantiene la
cuadrilla de procesos de trabajo, la escala y la apaga en orden. Decisiones 7 y 20 de
[decisions.md](../../../../docs/notes/decisions.md). El candado que elige una instancia activa
está en [shared](../../AGENTS.md); el ejecutor de trabajos, en [messaging](../messaging/AGENTS.md).

## Supervisor (paso 1.7a)

- `app worker` (sin pieza) es el rol `worker` entero (decisión 7). `app worker relay`, `orchestrator` y `jobs` siguen, para
  depurar.
- `app/shared/infrastructure/workers/supervisor.py`, `Supervisor`: arranca las piezas ligeras como hilos (relay y
  orquestador, sobre un mismo bus y candado; si hay varios contenedores, sus candados eligen uno activo de cada) y mantiene
  la cuadrilla de procesos de trabajo. Cada segundo sustituye a los hijos muertos y decide el tamaño de la cuadrilla (ver
  «Escalado»). Una pieza que termina sola se vuelve a arrancar a los 5 s.
- Cuadrilla: puerto `WorkerPool` (`app/shared/domain/workers.py`), adaptador `ProcessWorkerPool` (`multiprocessing`,
  arranque `spawn`) y doble `FakeWorkerPool`. Cada hijo ejecuta `run_job_runner_child` (`app/bootstrap/workers.py`): un
  `JobRunner` con su propia conexión a NATS y a MySQL, un trabajo cada vez, con prioridad baja (`nice`). Al encoger se van
  los más nuevos, después de terminar su trabajo.
- Apagado (SIGTERM o Ctrl+C):
  1. los hijos dejan de pedir trabajos y terminan el que llevan, hasta «Espera del apagado» (5 min);
  2. a los que siguen se les manda SIGTERM: el trabajo en curso se corta con `JobAborted`, vuelve a la cola (`nak`) y el
     hijo termina; el que no termina en 10 s se mata;
  3. después paran el orquestador y el relay, el último, para que publique los resultados que quedan.
- Los hijos ignoran Ctrl+C (llega a todo el grupo de procesos); el supervisor es quien lo gestiona.
- Ajustes «Supervisor» (`SupervisorSettings` en `app/bootstrap/workers.py`): mínimo (1) y máximo de procesos (0 =
  automático, núcleos − 1), minutos sin trabajo antes de quitar uno (2), tope de memoria (85 %), espera entre cambios
  (15 s), espera del apagado (5 min) y `nice` (10).
- Escalado (paso 1.7b, decisión 20). `ScalingPolicy` (`app/shared/domain/workers.py`) es una función pura con reloj
  inyectable. Cada ronda recibe el estado (`CrewState`): procesos, procesos ocupados, trabajos sin repartir, memoria y núcleos.
  1. Fuera del mínimo o del máximo se corrige al momento.
  2. Como mucho un cambio cada «Espera entre cambios».
  3. Uno más si hay trabajos esperando, cabe y la memoria está por debajo del tope (si no se puede leer, no frena).
  4. Uno menos tras «Minutos sin trabajo» sin nada esperando y con algún proceso de este contenedor libre; el siguiente
     espera otro periodo entero.
  5. Sin respuesta de NATS solo se aplican el mínimo y el máximo.
- Trabajos sin repartir: `EventBus.backlog(stream, consumer)` → `Backlog(waiting, in_flight)` (en JetStream,
  `num_pending` y `num_ack_pending` del consumidor `jobs`). Es la cola de toda la instancia: varios contenedores ven la misma.
- Procesos ocupados: cada hijo tiene una marca compartida (`multiprocessing.Value`) que el `JobRunner` enciende mientras
  ejecuta un trabajo (`on_busy`).
- Recursos: `ContainerResources` (`app/shared/infrastructure/workers/resources.py`) lee los límites del contenedor (cgroup v2,
  luego v1) y, si no hay, los de la máquina (`/proc/meminfo`, afinidad de CPU). La caché de ficheros que el kernel puede
  soltar no cuenta como memoria usada. Sin `psutil`.
- `max_ack_pending` del consumidor `jobs` = máximo de procesos (`max_jobs_in_flight`); lo pasan el supervisor y
  `app worker jobs`. Con varios contenedores comparten consumidor, así que el límite es el de un contenedor para toda la
  instancia.
- Eventos (decisión 15), escritos en el outbox con una transacción propia; si falla, solo queda un aviso en el log:
  `worker.started` (al arrancar, con los procesos iniciales), `worker.scaled` (cada cambio, con el motivo) y
  `worker.stopped` (tras el apagado). Cada supervisor se identifica con `node`: el hostname del contenedor y 6 caracteres
  aleatorios. El orquestador los recibe y, de momento, los ignora.
- Docker debe dar al contenedor más tiempo de parada que la espera del apagado (`stop_grace_period`). En el compose de
  desarrollo, el servicio `supervisor` (`app worker`) tiene 6 min; los servicios sueltos `relay`, `orchestrator` y `jobs` ya
  no existen.

## Visibilidad (paso 1.7c)

- Tabla `worker_nodes`, una fila por supervisor (`node`): hostname, arranque, último latido, parada, procesos, ocupados,
  máximo y memoria. Puerto `WorkerNodes` (`app/shared/domain/workers.py`) y adaptador `SqlAlchemyWorkerNodes`
  (`app/shared/infrastructure/workers/nodes.py`).
- Latido: al final de cada ronda, si han pasado «Latido del supervisor» segundos (10), el supervisor llama a `heartbeat`
  con un `NodeBeat` y el corte de olvido (ahora − «Horas que se guardan…», 24 h). `worker_node_heartbeat`
  (`app/bootstrap/workers.py`) guarda la fila y borra las vistas por última vez antes del corte, en una transacción propia.
  Tras el apagado manda un último latido con `stopped`. Un latido que falla solo deja un aviso en el log.
- «Caído» no se escribe: `WorkerNode.state` lo calcula al leer, si no hay latido en «Sin latido para darlo por caído» (30 s,
  mayor que el latido). Un contenedor matado no puede anotar que murió.
- Pantalla: sección «Workers» de «Estado» (`app/bootstrap/backoffice/status.py`, `worker_rows`), una fila por nodo con
  estado Activo, Parado o Caído. Fechas en UTC.
- Los tres valores están en los ajustes «Supervisor».

## Pendiente

- Nada del supervisor. Desde el 1.8 el procesado de vídeo es un flujo más que ejecutan sus procesos; el servicio `worker`
  de RQ ya no existe (B-089).
