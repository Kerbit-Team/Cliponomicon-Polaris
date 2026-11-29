# media — notas

Ficheros de vídeo: almacenamiento, FFmpeg, procesado, entrega y aviso a Discord. `worker_events` y su
pantalla guardan lo que escribía el worker de RQ, retirado en el 1.8b (B-134). Antes de tocarlo, lee [media.md](../../../docs/rules/media.md).

## Flujo de procesado (orquestador, 1.8)

Lo arranca `videos.clip.created` (subida) o `media.processing.requested` («Reprocesar»): flujo
`media.clip.processing` del orquestador, con dos pasos que ejecuta el `JobRunner` del supervisor
(`JOB_ROUTES` en `wiring.py`).

1. `jobs.media.clip.process` → `ProcessClipHandler` → `ProcessVideo.execute` (sesión propia por orden;
   cada cambio de estado con su `commit`). Si el clip ya está `ready`, no hace nada (la orden puede repetirse).
   - `mark_processing` → `FfmpegVideoTranscoder.transcode`:
     - ffprobe de origen (dimensiones, códec, duración, fecha de creación de metadatos).
     - Ajusta a la relación de aspecto más cercana (4:3, 16:9, 21:9) con scale+pad.
     - Genera `original_h264.mp4` (solo si el origen es AV1), `low_h264.mp4` (≤720p) y `thumbnail.jpg`,
       primero en `processing_tmp/<id>/` y luego los mueve a `variants/<id>/` y `thumbnails/<id>/`.
     - Cada FFmpeg tiene el límite de «Procesado › Tiempo máximo por trabajo»; si se pasa, es un fallo temporal.
   - Éxito → `mark_processed` (`ready`, variantes, dimensiones, `source_created_at` de los metadatos si existe).
   - Fallo → fila en `video_processing_errors` y `mark_failed`:
     - Permanente (`PermanentProcessingError`: original ausente o que ffprobe no lee) → `failed` y
       `PermanentJobError`: el flujo muere sin reintentos.
     - Temporal → `pending` si quedan reintentos de «Orquestación» (`last_attempt` falso), `failed` en el último.
2. `jobs.media.discord.notify` → `NotifyClipReadyHandler`: avisa si está activo, el clip está `ready` y la ACL deja a un anónimo incrustarlo (`can(None, embed)`).
   Un error del webhook es temporal y se reintenta; nunca cambia el estado del clip.

El procesado ya no escribe en `worker_events` (B-134).

«Reprocesar» (super_admin): `POST /videos/{id}/processing/retry` o el
backoffice → `RetryVideoProcessing`: solo si está `failed` (409 si no); borra salidas, deja `pending`, escribe
`media.processing.requested` y la auditoría en un solo `commit`.

`app media resume-processing` (`app/bootstrap/media_cli.py`, 1.8b) → `ResumeProcessing`: escribe
`media.processing.requested` para los clips `pending` o `processing` sin flujo en marcha (clips de V1, flujos
muertos a medias). El flujo es «uno en marcha por clip», así que repetirlo no duplica nada.

## Entrega de ficheros

Rutas del módulo `media` (`media/entrypoints/routes.py`); comprueban el permiso de ver con `GetVideo` de `videos`.

- `/videos/{id}/download`: original como adjunto.
- `/videos/{id}/stream?variant_type=`: `low_h264` por defecto; `original` sirve el original sin exigir `ready`.
- `/clip/{id}`: prefiere `original_h264`, cae a `low_h264`. `/clip/{id}/h264`: siempre `low_h264`
  (es la URL que se publica en Discord).
- `/videos/{id}/thumbnail`: JPEG.
- Se sirven con `FileResponse` desde el proceso de la API (sin X-Accel/CDN).

## Almacenamiento en disco

```text
$VIDEO_STORAGE_PATH/
  originals/<video_id>/original.mp4|webm
  variants/<video_id>/original_h264.mp4, low_h264.mp4
  thumbnails/<video_id>/thumbnail.jpg
  processing_tmp/<video_id>/          (temporal durante el transcode)
```

Avatares de usuario e imágenes de categorías se guardan como BLOB en MySQL.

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
    participant DW as Discord

    UP->>OB: videos.clip.created o media.processing.requested (mismo commit)
    OB->>OR: evento
    OR->>OB: flujo media.clip.processing + jobs.media.clip.process (attempt, last_attempt)
    OB->>JR: orden
    JR->>PV: execute(clip_id, last_attempt)
    PV->>TR: transcode (cada FFmpeg con su límite)
    alt éxito
        PV->>PV: mark_processed (ready)
        JR->>OB: worker.job.succeeded
        OR->>OB: jobs.media.discord.notify
        OB->>JR: orden
        JR->>DW: notify_video_ready (si está activo y es público)
        JR->>OB: worker.job.succeeded → flujo completed
    else original ausente o ilegible
        PV->>PV: mark_failed (failed)
        JR->>OB: worker.job.failed permanent → flujo dead
    else fallo temporal
        PV->>PV: mark_failed (pending; failed si era el último intento)
        JR->>OB: worker.job.failed → el orquestador reintenta o marca dead
    end
```

## Ficheros por un enlace temporal

`/links/{code}/stream`, `/thumbnail`, `/download` y `/clip` (B-069) usan las mismas respuestas que las rutas de
`/videos/{id}` y `/clip/{id}` (`_stream_response`, `_download_response`…), con un `GetVideo` que pregunta al enlace
(`get_get_video_by_link`). «Incrustar» es `/links/{code}/clip`. Todo fallo del enlace, también la acción que no da,
es el mismo 404.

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

- Retirar `worker_events`, su pantalla y su tabla (B-134).
- Si el flujo muere sin que `ProcessVideo` termine (supervisor caído en el último intento, paso sin respuesta), el clip
  queda en `pending` o `processing` y «Reprocesar» da 409. La salida es «Flujos muertos › Reintentar» o
  `app media resume-processing`. Tampoco se impide reintentar un flujo muerto de un clip que ya se reprocesó con otro flujo.
- Entrega por Nginx con `X-Accel-Redirect` (B-040).
