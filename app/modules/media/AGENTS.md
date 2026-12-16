# media — notas

Ficheros de vídeo: almacenamiento, FFmpeg, procesado, entrega y aviso a Discord.
Antes de tocarlo, lee [media.md](../../../docs/rules/media.md).

## Qué es de `media` y qué de `videos` (B-101)

- `media` es dueño de los ficheros, las variantes y los errores (`ProcessingRecords` los escribe, `FilesOfClips` los lee por
  lotes). El estado, el tamaño, la duración y la miniatura son columnas de `videos`, que filtra y ordena por ellas: se
  cambian con `ClipProcessing` (`videos.public`), sin `commit`, para guardar las dos partes juntas.
- **Primero el clip, después lo que cuelga de él:** `False` es que ya no existe, y no se escribe nada más.
- **Sin importar en círculo:** de `videos`, solo `entrypoints` y `wiring.py` usan `media`, que no importa ese `wiring.py`.

## Flujo de procesado (orquestador, 1.8)

Lo arranca `videos.clip.created` (subida) o `media.processing.requested` («Reprocesar»): flujo
`media.clip.processing` del orquestador, con dos pasos que ejecuta el `JobRunner` del supervisor
(`JOB_ROUTES` en `wiring.py`).

1. `jobs.media.clip.process` → `ProcessClipHandler` → `ProcessVideo.execute` (sesión propia por orden;
   cada cambio de estado con su `commit`). Si el clip ya está `ready`, no hace nada (la orden puede repetirse).
   - `processing` → `FfmpegVideoTranscoder.transcode`:
     - ffprobe de origen (dimensiones, códec, duración, fecha de creación de metadatos).
     - Ajusta a la relación de aspecto más cercana (4:3, 16:9, 21:9) con scale+pad.
     - Genera `original_h264.mp4` (solo si el origen es AV1), `low_h264.mp4` (≤720p) y `thumbnail.jpg`,
       primero en `processing_tmp/<id>/` y luego los mueve a `variants/<id>/` y `thumbnails/<id>/`.
     - Cada FFmpeg tiene el límite de «Procesado › Tiempo máximo por trabajo»; si se pasa, es un fallo temporal.
   - Éxito → `ready`, dimensiones, `source_created_at` de los metadatos si existe, y las variantes.
   - Fallo → el estado nuevo y una fila en `video_processing_errors`:
     - Permanente (`PermanentProcessingError`: original ausente o que ffprobe no lee) → `failed` y
       `PermanentJobError`: el flujo muere sin reintentos.
     - Temporal → `pending` si quedan reintentos de «Orquestación» (`last_attempt` falso), `failed` en el último.
2. `jobs.notifications.discord.clip_ready`: el aviso a Discord, que vive en `notifications` desde B-102. Un error del
   webhook se reintenta y nunca cambia el estado del clip.

«Reprocesar» (super_admin): `POST /videos/{id}/processing/retry` o el backoffice, los dos en `videos`, que pinta el
clip → `RetryVideoProcessing`: solo si está `failed` (409 si no); borra salidas, deja `pending`, escribe
`media.processing.requested` y la auditoría en un solo `commit`.

`app media resume-processing` (`app/bootstrap/media_cli.py`, 1.8b) → `ResumeProcessing`: escribe
`media.processing.requested` para los clips `pending` o `processing` sin flujo en marcha (clips de V1, flujos
muertos a medias). El flujo es «uno en marcha por clip», así que repetirlo no duplica nada.

## Cambio de miniatura (B-074, decisión 36)

- `PUT`/`DELETE /videos/{id}/thumbnail` → `RequestThumbnail`: dueño o admin, clip `ready`. Deja la miniatura
  `pending` con un `request_id` nuevo y escribe `media.thumbnail.requested`, en un solo `commit`. Una imagen subida se
  guarda antes en `thumbnail_uploads/<id>/<request_id>`, comprobada por sus primeros bytes (JPEG, PNG o WebP).
- Flujo `media.thumbnail.change`, un flujo por petición, con un paso: `jobs.media.thumbnail.extract` (un fotograma)
  o `jobs.media.thumbnail.normalize` (la imagen a JPEG de 1280 px de ancho como mucho, sin metadatos). Los dos los
  ejecuta `ChangeThumbnailHandler`.
- **Gana la última petición:** el manejador no hace nada si el `request_id` ya no es el del clip. Lo comprueba al
  empezar y otra vez, con un `UPDATE` condicional, antes de mover el fichero nuevo a su sitio. Al terminar cierra la
  petición, así que la misma orden repetida no hace nada.
- La nueva se hace en `thumbnail_tmp/`, entra con un `rename` y sube `thumbnail_version` (`?v=` de la URL). Un fallo
  permanente la deja `failed` al momento; uno temporal, en el último intento. La anterior se queda siempre.
- El procesado usa el instante de Configuración › Miniaturas (0 s), siempre dentro del clip (`frame_instant`): un clip
  de 1 s ya no falla (B-128).

## Entrega de ficheros

Rutas del módulo `media` (`media/entrypoints/routes.py`); comprueban el permiso de ver con `GetVideo` de `videos`.

- `/videos/{id}/download`: original como adjunto.
- `/videos/{id}/stream?variant_type=`: `low_h264` por defecto; `original` sirve el original sin exigir `ready`.
- `/clip/{id}`: prefiere `original_h264`, cae a `low_h264`. `/clip/{id}/h264`: siempre `low_h264`
  (es la URL que se publica en Discord).
- `/videos/{id}/thumbnail`: JPEG.
- Se sirven con `FileResponse` desde el proceso de la API (sin X-Accel/CDN).
- `/links/{code}/stream`, `/thumbnail`, `/download` y `/clip` («Incrustar») dan las mismas respuestas por un enlace temporal
  (B-069): su `GetVideo` pregunta al enlace (`get_get_video_by_link`), y todo fallo del enlace es el mismo 404.

## Almacenamiento en disco

```text
$VIDEO_STORAGE_PATH/
  originals/<video_id>/original.mp4|webm
  variants/<video_id>/original_h264.mp4, low_h264.mp4
  thumbnails/<video_id>/thumbnail.jpg
  processing_tmp/<video_id>/          (temporal durante el transcode)
  thumbnail_uploads/<video_id>/<request_id>   (imagen subida, hasta que el worker la normaliza)
  thumbnail_tmp/<video_id>/<request_id>/      (temporal de un cambio de miniatura)
```

**Quien cambia los ficheros de un clip lo mide después** con `ClipProcessing.measure_files`, en el mismo `commit` (B-077).

## Diagrama: procesado de un clip

```mermaid
sequenceDiagram
    autonumber
    participant UP as Subida o «Reprocesar»
    participant OB as Outbox y relay
    participant OR as Orquestador
    participant JR as JobRunner (supervisor)
    participant PV as ProcessVideo
    participant TR as FfmpegVideoTranscoder
    participant NT as notifications (Discord)

    UP->>OB: videos.clip.created o media.processing.requested (mismo commit)
    OB->>OR: evento
    OR->>OB: flujo media.clip.processing + jobs.media.clip.process (attempt, last_attempt)
    OB->>JR: orden
    JR->>PV: execute(clip_id, last_attempt)
    PV->>TR: transcode (cada FFmpeg con su límite)
    alt éxito
        PV->>PV: ready y variantes
        JR->>OB: worker.job.succeeded
        OR->>OB: jobs.notifications.discord.clip_ready
        OB->>JR: orden
        JR->>NT: clip_ready (una vez, si está activo y es público)
        JR->>OB: worker.job.succeeded → flujo completed
    else original ausente o ilegible
        PV->>PV: failed y su error
        JR->>OB: worker.job.failed permanent → flujo dead
    else fallo temporal
        PV->>PV: pending y su error (failed si era el último intento)
        JR->>OB: worker.job.failed → el orquestador reintenta o marca dead
    end
```

## Diagrama: acceso a ficheros de vídeo

```mermaid
flowchart TD
    A["GET /videos/id/stream · /download · /thumbnail · /clip/id<br/>(módulo media)"] --> B{"¿Hay token?"}
    B -- no --> C[usuario anónimo]
    B -- sí, válido --> D[usuario autenticado]
    B -- sí, inválido --> C
    C --> E{"ACL: can(ver), o can(descargar) en /download"}
    D --> E
    E -- no --> F[403]
    E -- permitido --> G{endpoint}
    G -- download --> H["original como attachment"]
    G -- "stream?variant_type=original" --> H2["original inline"]
    G -- "stream (otras variantes), clip" --> I{"¿ready?"}
    I -- no --> J[409]
    I -- sí --> K["variante: low_h264, o original_h264 en /clip"]
    G -- thumbnail --> L["thumbnail.jpg"]
    H & H2 & K & L --> M{"¿existe en disco?"}
    M -- no --> N[404]
    M -- sí --> O["FileResponse desde Uvicorn"]
```

## Pendiente

- Si el flujo muere sin que `ProcessVideo` termine (supervisor caído en el último intento, paso sin respuesta), el clip
  queda en `pending` o `processing` y «Reprocesar» da 409. La salida es «Flujos muertos › Reintentar» o
  `app media resume-processing`. Tampoco se impide reintentar un flujo muerto de un clip que ya se reprocesó con otro flujo.
- Entrega por Nginx con `X-Accel-Redirect` (B-040).
