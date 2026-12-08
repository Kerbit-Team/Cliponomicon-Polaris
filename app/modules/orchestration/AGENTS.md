# orchestration — notas

Flujos de varios pasos, sus reintentos y muertos, y las tareas programadas. Dueño de las tablas
`flows`, `flow_steps` y `schedules`. Decisiones 16 a 21 de
[decisions.md](../../../docs/notes/decisions.md). Las órdenes las ejecuta el `JobRunner` de
[messaging](../../shared/infrastructure/messaging/AGENTS.md).

## Orquestador (paso 1.6a)

- Módulo `orchestration` (dueño de `flows` y `flow_steps`). Como el resto, solo usa el `public.py` de otros módulos.
- Flujos en código (`app/modules/orchestration/flows/__init__.py`, `FLOWS`): `FlowDefinition` con el evento que lo arranca
  (`trigger`), qué datos coge del evento (`context`; None = no es para este flujo) y sus pasos (`StepDefinition`: nombre y
  la orden que manda). Los pasos van uno detrás de otro.
- Órdenes: `JobOrder` en `app/shared/domain/events.py` (`job_type` `<módulo>.<entidad>.<acción>`, subject
  `cliponomicon.jobs.<job_type>`), con el mismo sobre que los eventos.
- Resultado de un trabajo: `worker.job.succeeded` y `worker.job.failed` (`app/shared/domain/jobs.py`), con el id de la orden
  (`job_id`) y, si falla, el error y si es permanente. Los escribe el ejecutor de trabajos.
- Motor (`application/engine.py`, `Orchestrator`):
  - un evento que arranca un flujo crea el flujo y manda la primera orden en la misma transacción (puerto `Outbox` de
    `shared`, que deja elegir el id de la orden y pasar la correlación del flujo y la causa);
  - un éxito marca el paso y manda la siguiente orden, o cierra el flujo como completado;
  - un fallo temporal deja el paso esperando (1, 5 y 15 min; luego se repite la última espera); agotados los reintentos, o
    con un error permanente, el paso y el flujo quedan muertos;
  - un resultado de una orden vieja (un reintento la adelantó) se ignora;
  - `tick()`: manda los reintentos que tocan y da por fallido (temporal) un paso sin señales tras
    `step_timeout_minutes`, contados desde su último `worker.job.running` (`alive_at`) o, si no llegó ninguno, desde
    que se mandó la orden (B-080). Un trabajo colgado pero con el worker vivo sigue avisando y no se da por fallido.
- Proceso (`infrastructure/service.py`): una sola instancia activa (candado `orchestrator`), consumidor duradero
  `orchestrator` sobre `cliponomicon.events.>`; cada evento se apunta en `processed_messages` en la misma transacción que su
  efecto y se confirma después del commit; si falla, se deshace todo y se pide de nuevo a los 5 s. Tras cada lectura (hasta
  1 s de espera), `tick()`. Corre como hilo del supervisor (servicio `supervisor` del compose de desarrollo);
  `app worker orchestrator`, para depurar.
- Ajustes «Orquestación» (`OrchestrationSettings` en su `public.py`): reintentos (3), tres esperas (1, 5 y 15 min), tiempo sin
  respuesta (60 min) y días que se guardan los flujos muertos y los terminados (30; la purga llega en el 1.6c).
- Flujos declarados: `orchestration.flows.purge` (lo lanza el scheduler) y `videos.clip.deletion` (`flows/clip_deletion.py`): al borrar un clip (`videos.clip.deleted`), media
  borra sus ficheros (`jobs.media.files.delete`). `DeleteVideo` ya no borra ficheros.
- `media.clip.processing` (`flows/clip_processing.py`, 1.8a): lo arrancan `videos.clip.created` y
  `media.processing.requested` (`trigger` admite una tupla). Pasos `process` y `notify_discord`.
- `accounts.users.merge` (`flows/user_merge.py`, B-082): lo arranca `accounts.users.merged`. Pasos, en orden:
  `videos`, `interactions`, `access` y `clippers` pasan lo suyo a la cuenta que se queda; el último borra la eliminada
  (`jobs.accounts.user.delete_merged`).
- `one_running_per_context` (1.8b): si ya hay un flujo en marcha de ese tipo con el mismo contexto, el evento se
  ignora (queda en el log). Lo usa `media.clip.processing`, para no avisar dos veces a Discord.
- La fábrica de cada orden recibe el contexto y el intento (`StepAttempt`: `number`, `last`); `last` es verdadero cuando
  ya no quedan reintentos de «Orquestación».

## Scheduler (paso 1.6c)

- Dentro del orquestador (decisión 21): solo el activo, el que tiene el candado, lanza tareas, así que ninguna se ejecuta
  dos veces. Una tarea programada arranca un flujo normal, con sus reintentos y muertos.
- Declaración en código, junto a los flujos (`app/modules/orchestration/flows/__init__.py`, `SCHEDULES`):
  `ScheduleDefinition` con nombre, título, flujo, cron por defecto y qué hacer si se perdió la hora (`MissedRun`:
  `run_on_start` o `skip`).
- Tabla `schedules` (una fila por tarea): el cron vigente, la opción de hora perdida, la próxima y la última ejecución y el
  flujo que lanzó (su resultado es el estado de ese flujo). La fila se crea la primera vez que el orquestador la ve.
- Cron con `cronsim` (sin dependencias), leído en la zona horaria del ajuste «Zona horaria de las tareas programadas»
  (Orquestación, Europe/Madrid por defecto desde B-078; antes, UTC). Las fechas se guardan en UTC. Una hora que no existe ese día por el cambio de hora se
  ejecuta en el salto.
- Al tomar el relevo (`sync`): las tareas nuevas se guardan; una hora vencida hace más de un minuto se lanza una vez
  (`run_on_start`), aunque se perdieran varias, o se salta a la siguiente (`skip`). Después, cada vuelta del orquestador
  lanza las tareas que tocan, en la misma transacción que mueve su próxima hora.
- Un cambio de zona horaria se aplica desde la siguiente ejecución de cada tarea.
- Primera tarea: `orchestration.flows.purge`, cada día a las 03:30, «lanzar al iniciar». Su flujo manda la orden
  `orchestration.flows.purge`, que borra los flujos terminados (completados, cancelados y descartados) por su fecha de fin
  y los muertos por su última actualización, según los días de Orquestación (0: no se borran).

## Acciones de las personas sobre flujos y tareas (paso 1.6d)

- Segunda tarea: `accounts.sessions.purge` (1.9c), cada día a las 03:45, «lanzar al iniciar». Su flujo manda la orden
  `accounts.sessions.purge`, que ejecuta `accounts` (ver su `AGENTS.md`).
- El motor gana `cancel`, `retry` y `discard`; el scheduler, `reschedule` y `run_now`. Las pantallas los usan a través de
  `ManageFlows` y `ManageScheduledTasks` (`application/operations.py`), que auditan y guardan en la misma transacción.
- Cancelar: solo un flujo en curso. No se manda nada más y un resultado tardío se ignora; un trabajo que ya está en
  marcha no se interrumpe.
- Reintentar: solo un flujo muerto. Su paso muerto vuelve a empezar con todos los intentos y una orden nueva.
- Descartar: solo un flujo muerto. Queda cerrado y la purga lo olvida como a los terminados.
- La API escribe esas órdenes en el outbox, igual que el orquestador, y no habla con el bus.
- Candado de fila: el orquestador y las acciones leen el flujo con `SELECT … FOR UPDATE` (`get(lock=True)`,
  `find_by_job`, `due`), así que una persona y el orquestador nunca se pisan el mismo flujo.
- «Lanzar ahora» arranca el flujo de la tarea sin mover su próxima hora. Cambiar la programación recalcula la próxima
  hora desde ahora.

## Pendiente

- El procesado de vídeo como flujo (B-089, paso 1.8).
