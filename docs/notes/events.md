# Catálogo de eventos

Eventos de dominio que emiten los módulos. Un evento es un hecho ya ocurrido, en pasado; las órdenes
("procesa este clip") son trabajos de la cola, no eventos.

Estado: `videos.clip.created`, `videos.clip.deleted` (desde el 1.5a), `media.processing.requested` (1.8a) y
`accounts.users.merged` (B-082) se escriben en el outbox y el relay los publica. Los que pone «por definir» están en diseño (B-087).

Para añadir un evento: subclase de `DomainEvent` (`app/shared/domain/events.py`) en `domain/events.py` del módulo, exportada
en su `public.py`; la entidad lo registra con `record_event` y el caso de uso la pasa a `unit_of_work.track`.

## Convenciones

- Nombre: `<módulo>.<entidad>.<verbo en pasado>`, en inglés y minúsculas. Ej.: `videos.clip.created`.
- Subject de NATS: `cliponomicon.events.<nombre>`. Permite suscribirse con comodines,
  p. ej. `cliponomicon.events.media.>`.
- La versión del evento va en el propio mensaje, no en el nombre ni en el subject.
- Cada evento es una clase Pydantic en el módulo que lo emite y se exporta desde su `public.py`.
- Al añadir, cambiar o retirar un evento, actualizar esta tabla.

## Formato (CloudEvents 1.0)

```json
{
  "specversion": "1.0",
  "id": "<uuid>",
  "source": "cliponomicon/<módulo>",
  "type": "<módulo>.<entidad>.<verbo>",
  "time": "<ISO 8601 UTC>",
  "datacontenttype": "application/json",
  "dataversion": 1,
  "correlationid": "<request_id de origen>",
  "causationid": "<id del evento o trabajo que lo causó, o null>",
  "actorid": "<id del usuario, o null si es el sistema>",
  "data": { }
}
```

- Las extensiones propias son `dataversion`, `correlationid`, `causationid` y `actorid`.
- `data` lleva los datos que necesitan sus consumidores para funcionar sin llamar al emisor, no solo identificadores.
- Versionado:
  - Se prefieren los cambios compatibles (añadir campos opcionales), que no suben la versión.
  - Si un cambio rompe (quitar, renombrar o cambiar el tipo de un campo), se sube `dataversion`.
  - Conviven como mucho la versión actual y la anterior. Un conversor traduce la anterior y se borra cuando caducan los eventos antiguos (retención de JetStream y purga del outbox).

## Primera iteración

Con la orquestación central decidida, el consumidor directo de todos los eventos es el orquestador.
La columna «Consumidores previstos» indica a qué módulos acaba llegando el efecto, a través de las órdenes que envía el orquestador.

| Evento | Emite | Consumidores previstos | Campos principales |
| --- | --- | --- | --- |
| `videos.clip.created` | `videos` | `media` (flujo `media.clip.processing`), `clippers` | `clip_id`, `owner_id`, `title`, `original_filename`, `created_at` (sin `is_registered_only` desde la ACL, B-068) |
| `videos.clip.updated` | `videos` (se editan el título, la descripción, las categorías o los tags; B-073) | orquestador (flujo `clippers.profile.refresh`) | `clip_id`, `owner_id` |
| `videos.clip.deleted` | `videos` | orquestador (flujo `videos.clip.deletion`: `media` borra los ficheros, `access` las reglas y `clippers` recuenta al dueño) | `clip_id`, `owner_id`, `title` |
| `discovery.carousel.selected` | `discovery` (la tarea diaria eligió el carrusel; un recálculo a mitad de día no lo emite; B-078) | orquestador (flujo `notifications.discord.carousel`: mensaje al webhook del carrusel; B-079) | `day` (fecha local), `clip_ids` |
| `access.rules.changed` | `access` (se crea o se borra una regla, en la misma transacción; B-073) | orquestador: regla de un clip → `clippers.profile.refresh` del dueño; de la instancia, una categoría o un tag → `clippers.profiles.rebuild` | `scope_type`, `scope_id`, `clip_owner_id` (solo en una regla de clip) |
| `media.processing.requested` | `media` («Reprocesar» de un clip `failed`) | `media` (flujo `media.clip.processing` de nuevo) | `clip_id` |
| `media.processing.started` | `media` | registro operativo | por definir |
| `media.processing.completed` | `media` | `videos` (marca listo), `notifications` (Discord), registro operativo | por definir |
| `media.processing.failed` | `media` | `videos` (marca fallido), registro operativo | por definir |
| `media.thumbnail.requested` | `media` (`PUT`/`DELETE /videos/{id}/thumbnail`, B-074) | orquestador (flujo `media.thumbnail.change`) | `clip_id`, `request_id`, `at_seconds` (un fotograma) o `upload` (ruta de la imagen subida, bajo el almacenamiento) |
| `media.thumbnail.updated` | `media` (la nueva miniatura está en su sitio) | registro; sin consumidor todavía | `clip_id`, `request_id`, `version` |
| `media.thumbnail.failed` | `media` (el cambio falló del todo; la anterior se queda) | registro; sin consumidor todavía | `clip_id`, `request_id`, `error` |
| `accounts.user.updated` | `accounts` | módulos con copia local del nombre o avatar | por definir |
| `accounts.user.deleted` | `accounts` | `videos`, `interactions`, `clippers` | por definir |
| `accounts.users.merged` | `accounts` (`MergeUsers`, en la misma transacción que la fusión; B-082) | orquestador (flujo `accounts.users.merge`: `videos`, `interactions`, `access` y `clippers` pasan lo suyo a la cuenta que se queda, en ese orden, y `accounts` borra la otra al final) | `survivor_id`, `removed_id` |
| `backups.destination.saved` | `backups` (se crea un destino de copias o cambia su carpeta; B-080) | orquestador (flujo `backups.destination.check`: el worker prueba a escribir en la carpeta) | `destination_id` |
| `backups.copies.deletion_requested` | `backups` (el super admin borra copias en «Copias de seguridad»; quedan «Borrando»; B-080) | orquestador (flujo `backups.copies.delete`: el worker borra sus ficheros y luego sus filas) | `copy_ids` |
| `worker.job.succeeded` | `worker` (ejecutor de trabajos) | orquestador (avanza el flujo) | `job_id`, `job_type` |
| `worker.job.running` | `worker` (ejecutor de trabajos), cada tercio de «Orquestación › Sin respuesta» mientras dura un trabajo (B-080) | orquestador (el plazo de «Sin respuesta» del paso cuenta desde aquí) | `job_id`, `job_type` |
| `worker.job.failed` | `worker` (ejecutor de trabajos) | orquestador (reintenta o marca muerto) | `job_id`, `job_type`, `error`, `permanent` |
| `worker.started` | `worker` (supervisor) | orquestador, vista de actividad | `node`, `processes` |
| `worker.stopped` | `worker` (supervisor) | orquestador, vista de actividad | `node` |
| `worker.scaled` | `worker` (supervisor) | vista de actividad | `node`, `processes_before`, `processes_after`, `reason` (`minimum`, `maximum`, `backlog` o `idle`) |

Los eventos de comentarios, vistos, carrusel, backups, etc. se añaden al implementar cada requisito de V2.

## Órdenes y trabajos

Una orden dice qué hay que hacer y tiene un único destinatario: el módulo que sabe hacerla. Las envía el orquestador
y cada una es un paso de un flujo.

- Nombre y subject: `cliponomicon.jobs.<módulo>.<entidad>.<acción>`. Ej.: `cliponomicon.jobs.media.clip.process`.
- El motor dice a cada orden qué intento es (`StepAttempt`: número y si es el último); la orden lo lleva si el
  manejador lo necesita, como `jobs.media.clip.process` para saber si deja el clip `failed` o `pending`.
- Mismo formato CloudEvents y mismas reglas de versionado que los eventos.
- Cada módulo declara sus órdenes en su `public.py`, como subclases de `JobOrder` (`app/shared/domain/events.py`). No hay
  una lista central en `shared`.
- El id del sobre de cada orden es el `job_id` con el que el ejecutor contesta (`worker.job.*`).
- Quién ejecuta cada orden: el `wiring.py` del módulo la une a su manejador (`JOB_ROUTES`, lista de `JobRoute`) y
  `app/bootstrap/messaging.py` (`job_routes()`) las reúne para el ejecutor. El manejador debe poder repetirse sin daño.
- Un manejador lanza `PermanentJobError` cuando reintentar no sirve; cualquier otro error cuenta como temporal.

| Orden | La ejecuta | La envía | Campos principales |
| --- | --- | --- | --- |
| `jobs.orchestration.flows.purge` | `orchestration` | orquestador (tarea programada de purga) | sin campos |
| `jobs.accounts.sessions.purge` | `accounts` | orquestador (tarea programada `accounts.sessions.purge`, 1.9c) | sin campos |
| `jobs.videos.clips.reassign` | `videos` | orquestador (flujo `accounts.users.merge`, primer paso; B-082) | `survivor_id`, `removed_id` |
| `jobs.interactions.user.merge` | `interactions` | orquestador (flujo `accounts.users.merge`, segundo paso): favoritos, vistos, reacciones y comentarios, sin repetidos | `survivor_id`, `removed_id` |
| `jobs.access.user.merge` | `access` | orquestador (flujo `accounts.users.merge`, tercer paso): reglas (gana el bloqueo) y autor de los enlaces temporales | `survivor_id`, `removed_id` |
| `jobs.clippers.user.merge` | `clippers` | orquestador (flujo `accounts.users.merge`, cuarto paso): recuento, clip estrella y perfil de la eliminada | `survivor_id`, `removed_id` |
| `jobs.accounts.user.delete_merged` | `accounts` | orquestador (flujo `accounts.users.merge`, último paso; B-082). Borra la cuenta eliminada solo si sigue bloqueada con el nombre `merged-<id>`; repetida, no hace nada | `survivor_id`, `removed_id` |
| `jobs.backups.destination.check` | `backups` | orquestador (flujo `backups.destination.check`; B-080). Guarda el resultado en el destino; un destino ya borrado no hace nada | `destination_id` |
| `jobs.backups.database.run` | `backups` | orquestador: flujo `backups.database` y su tarea programada, cada día a las 03:30 en la zona de las tareas (B-080). Una a la vez (candado `backups.database`) | sin campos |
| `jobs.backups.videos.run` | `backups` | orquestador: flujo `backups.videos` y su tarea programada, los domingos a las 04:30 en la zona de las tareas (B-080). Una a la vez (candado `backups.videos`): volcado emparejado, ficheros completos o incrementales según la cadena y `manifest.json` | sin campos |
| `jobs.backups.copies.delete` | `backups` | orquestador (flujo `backups.copies.delete`; B-080). Con el candado del tipo de cada copia: si se está haciendo una copia, falla y el paso se reintenta. Las de vídeos, de la más nueva a la más antigua; la que no se puede borrar se queda con el error. Las que ya no están «Borrando» no se tocan | `copy_ids` |
| `jobs.access.links.purge` | `access` | orquestador (tarea programada `access.links.purge`, cada día a las 04:15 en la zona de las tareas; B-069) | sin campos |
| `jobs.media.files.delete` | `media` | orquestador (flujo `videos.clip.deletion`) | `clip_id` |
| `jobs.access.clip_rules.delete` | `access` | orquestador (flujo `videos.clip.deletion`, segundo paso; B-068). Borra las reglas y los enlaces temporales del clip (B-069) | `clip_id` |
| `jobs.media.clip.process` | `media` | orquestador (flujo `media.clip.processing`, 1.8a) | `clip_id`, `attempt`, `last_attempt` |
| `jobs.notifications.discord.clip_ready` | `notifications` | orquestador (flujo `media.clip.processing`, segundo paso). Antes `jobs.media.discord.notify` (B-102). Un aviso por clip como mucho (B-046) | `clip_id`, `last_attempt` |
| `jobs.notifications.discord.carousel` | `notifications` | orquestador (flujo `notifications.discord.carousel`, con `discovery.carousel.selected`; B-079). Un mensaje por día como mucho | `day`, `clip_ids`, `last_attempt` |
| `jobs.clippers.profile.refresh` | `clippers` | orquestador: último paso de `media.clip.processing` (con `clip_id`) y de `videos.clip.deletion` (con `user_id`), y flujo `clippers.profile.refresh` | `user_id` o `clip_id` (de él sale el dueño) |
| `jobs.discovery.carousel.select` | `discovery` | orquestador (tarea programada `discovery.carousel.daily`, cada día a las 00:00 en la zona de las tareas; B-078) | sin campos |
| `jobs.clippers.profiles.rebuild` | `clippers` | orquestador: flujo `clippers.profiles.rebuild` (uno a la vez) y su tarea programada, cada noche a las 03:45 | sin campos |
| `jobs.media.thumbnail.extract` | `media` | orquestador (flujo `media.thumbnail.change`, su único paso si se pidió un instante; B-074) | `clip_id`, `request_id`, `at_seconds`, `last_attempt` |
| `jobs.media.thumbnail.normalize` | `media` | orquestador (flujo `media.thumbnail.change`, su único paso si se subió una imagen) | `clip_id`, `request_id`, `upload`, `last_attempt` |

Las órdenes de backups, carrusel, etc. se añaden al implementar cada requisito de V2.

