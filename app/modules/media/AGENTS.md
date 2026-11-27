# media — notas

Ficheros de vídeo: almacenamiento, FFmpeg, cola RQ, procesado, entrega, `worker_events` y aviso
a Discord. Antes de tocarlo, lee [media.md](../../../docs/rules/media.md).

## Flujo de procesado (worker)

1. `main()`: conecta a Redis, registra eventos de arranque y **reconcilia**: reencola todos los vídeos
   `pending` existentes. Después `Worker([queue]).work()`.
2. `process_video_job(video_id)` → `ProcessVideo.execute` (`media`, con `MediaProcessingRepository` y una
   `SqlAlchemyUnitOfWork`; cada cambio de estado se guarda con su propio `commit`):
   - `mark_processing` → `FfmpegVideoTranscoder.transcode`:
     - ffprobe de origen (dimensiones, códec, duración, fecha de creación de metadatos).
     - Ajusta a la relación de aspecto más cercana (4:3, 16:9, 21:9) con scale+pad.
     - Genera `original_h264.mp4` (solo si el origen es AV1), `low_h264.mp4` (≤720p) y `thumbnail.jpg`,
       primero en `processing_tmp/<id>/` y luego los mueve a `variants/<id>/` y `thumbnails/<id>/`.
   - Éxito → `mark_processed` (`ready`, variantes, dimensiones, `source_created_at` de los metadatos del fichero si existe; si no, conserva el enviado al subir).
   - Error → `mark_failed` (`failed`) + fila en `video_processing_errors`; se relanza para que RQ
     reintente las veces de Configuración › Procesado.
3. Si queda `ready` y no es `is_registered_only`, notifica a Discord (opcional, fallos no bloqueantes).
4. Cada paso se persiste en `worker_events` para el backoffice.

Reintento manual (super_admin): `POST /videos/{id}/processing/retry` (módulo `media`) o `/admin/videos/{id}/processing/retry`
→ solo si no está `ready`; borra salidas, deja `pending`, hace `commit` y reencola con `force=True`.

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

## Diagrama: arranque del worker y procesado de un trabajo

```mermaid
sequenceDiagram
    autonumber
    participant W as worker main()
    participant RD as Redis / RQ
    participant DB as MySQL
    participant J as process_video_job
    participant PV as ProcessVideo (media)
    participant TR as FfmpegVideoTranscoder
    participant FS as video_storage
    participant DW as Discord

    W->>DB: worker_event jaimito.worker.waking_up
    W->>RD: ping
    W->>DB: worker_event redis_ready
    W->>DB: list_by_processing_status(pending)
    W->>RD: re-encola los pendientes (reconciliación)
    W->>DB: worker_event video.pending_jobs.reconciled
    W->>RD: Worker.work() (bloquea)
    RD->>J: job video-processing-id
    J->>DB: worker_event video.job.received
    J->>PV: execute(video_id, raise_on_error)
    PV->>DB: mark_processing + commit
    PV->>TR: transcode
    TR->>FS: ffprobe del original
    TR->>FS: ffmpeg → processing_tmp (original_h264 si es AV1, low_h264 ≤720p, thumbnail en el segundo 1)
    TR->>FS: mueve a variants/ y thumbnails/
    alt éxito
        PV->>DB: mark_processed (ready, variantes, dimensiones) + commit
        J->>DW: notify_video_ready (si está activo, es público y ready)
        J->>DB: worker_event video.processing.completed (+ discord.webhook.sent o failed)
    else error
        PV->>DB: mark_failed + video_processing_errors + commit
        J->>DB: worker_event video.processing.failed
        J-->>RD: excepción → RQ reintenta (Configuración › Procesado)
    end
```

## Diagrama: reintento desde el backoffice

```mermaid
sequenceDiagram
    autonumber
    participant BO as Backoffice
    participant R as POST /admin/videos/id/processing/retry
    participant VR as MediaProcessingRepository
    participant VS as VideoStorage
    participant Q as Cola RQ
    participant EV as AdminEventRecorder

    BO->>R: (super_admin)
    R->>VR: get_by_id
    alt no existe o ya está ready
        R->>EV: audit (rejected)
        R-->>BO: 404 / 409
    end
    R->>VS: delete_processing_outputs
    R->>VR: reset_processing (pending)
    R->>R: UnitOfWork.commit()
    R->>Q: enqueue(force=True)
    R->>EV: audit (success) + worker_event de retry solicitado
    R-->>BO: 200 AdminVideoDetail
```

## Diagrama: acceso a ficheros de vídeo

```mermaid
flowchart TD
    A["GET /videos/id/stream · /download · /thumbnail · /clip/id<br/>(módulo media)"] --> B{"¿Hay token?"}
    B -- no --> C[usuario anónimo]
    B -- sí, válido --> D[usuario autenticado]
    B -- sí, inválido --> C
    C --> E{"can_view_video"}
    D --> E
    E -- "is_registered_only y anónimo" --> F[403]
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

- Procesado en el orquestador y retirada de RQ (B-089, paso 1.8).
- Entrega por Nginx con `X-Accel-Redirect` (B-040).
