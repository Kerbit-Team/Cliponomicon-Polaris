# «Lanzar ahora» de «Tareas programadas» no se puede usar en el navegador

**Tipo:** bug
**Dónde:** `ScheduledTasksListing` en `app/modules/orchestration/entrypoints/backoffice.py`, con el renderizador
Primer (Mateu 3.0.11)
**Encontrado:** 2026-12-01, en la rama `backups/fase-a`, al lanzar a mano la copia de la base

El listado declara un botón de barra (`@list_toolbar_button("Lanzar ahora")`) que actúa sobre las filas
seleccionadas, pero Primer solo dibuja la columna de casillas cuando el listado es `Deletable` (en «Destinos de
copias» sí sale). En «Tareas programadas» no hay casillas, el botón queda desactivado y no hay forma de lanzar una
tarea desde la pantalla. `MateuTest` no lo detecta: selecciona la fila por API
(`test_the_tasks_screen_shows_when_each_task_runs_and_runs_it_now` pasa).

**Rodeo:** ninguno en la pantalla. El caso de uso funciona: `manage_tasks.run_now(schedule, actor)` desde
`open_orchestration_services()`.

**Propuesta:** comprobar qué marcador o capacidad hace que Primer muestre la selección sin `Deletable` (o mover
«Lanzar ahora» a un botón por fila) y, si es cosa de Mateu, avisar.

**Arreglarlo cuesta:** una rama `fix/` pequeña en orchestration, o un aviso a Mateu.
