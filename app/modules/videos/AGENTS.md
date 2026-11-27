# videos — notas

El clip: metadata, propietario, visibilidad, subida y borrado. Conserva las tablas de asignación
clip↔categoría y clip↔tag. Emite `videos.clip.created` y `videos.clip.deleted`
([events.md](../../../docs/notes/events.md)). Los ficheros y el procesado son de
[media](../media/AGENTS.md).

## Visibilidad y permisos (`videos/domain/video.py`)

- Ver: público si `is_registered_only=false`; si es `true`, cualquier usuario autenticado.
- Editar metadata: propietario, admin o super_admin.
- Borrar: propietario o super_admin.
- Favorito/reacción: autenticado y con permiso de ver. Máximo de tipos distintos configurable en el backoffice (sección «Interacciones», por defecto 2).

## Flujo de subida (`POST /videos`)

1. Normaliza título/descr./tags y calcula hash de la petición (metadata + contenido del fichero).
2. Si llega `Idempotency-Key`: busca/crea registro (`scope=videos.upload`, usuario, key).
   Repetición completada → devuelve la respuesta guardada; payload distinto o en curso → 409.
3. `UploadVideo`: genera UUID, `LocalVideoStorage.save_original` valida MIME, tamaño (en streaming por
   chunks de 1 MiB) y duración (ffprobe), y guarda en `originals/<id>/original.<ext>`.
4. Crea la fila `videos` con `processing_status=pending` y hace `commit`; si falla, `rollback` y borra el original.
5. Encola en RQ con job id `video-processing-<id>` (idempotente: no reencola si ya está en cola/activo).
   Si Redis falla → borra el vídeo (con su `commit`) y los ficheros y responde 503.
6. Responde 201 sin esperar al procesado.

## Diagrama: subida de vídeo

```mermaid
sequenceDiagram
    autonumber
    participant C as Cliente
    participant R as POST /videos
    participant IR as IdempotencyRepository
    participant UV as UploadVideo
    participant VS as LocalVideoStorage
    participant FP as ffprobe
    participant VR as VideoRepository
    participant Q as RqVideoProcessingQueue
    participant RD as Redis

    C->>R: multipart (file, metadata) + Idempotency-Key opcional
    R->>R: normaliza los campos y calcula el hash (metadata + contenido)
    opt hay Idempotency-Key
        R->>IR: get o start(scope videos.upload, user, key)
        alt completada con el mismo hash
            R-->>C: respuesta guardada (replay)
        else hash distinto, o aún en curso
            R-->>C: 409
        end
    end
    R->>UV: execute(command)
    UV->>VS: save_original (valida MIME, escribe por chunks de 1 MiB, comprueba el tamaño)
    VS->>FP: duración
    alt vacío, demasiado grande, demasiado largo o MIME no permitido
        VS-->>R: VideoUploadError (se borra la carpeta)
        R-->>C: 400 / 413
    end
    UV->>VR: create(status=pending)
    UV->>UV: UnitOfWork.commit() (si falla: rollback y borra el original)
    R->>Q: enqueue(video_id)
    Q->>RD: fetch_job(video-processing-id); si no está activo, se encola
    alt Redis falla
        R->>VR: delete
        R->>R: UnitOfWork.commit()
        R->>VS: delete_video_files
        R-->>C: 503
    end
    R->>IR: complete(201, body)
    R-->>C: 201 VideoDetail (pending)
```

## Diagrama: estados de un vídeo

```mermaid
stateDiagram-v2
    [*] --> pending: POST /videos
    pending --> processing: el worker toma el job
    processing --> ready: transcode correcto
    processing --> failed: error (reintento de RQ ⇒ vuelve a processing)
    failed --> pending: retry de super_admin (borra las salidas)
    processing --> pending: retry de super_admin
    pending --> pending: retry de super_admin / reconciliación al arrancar
    ready --> [*]: DELETE
    failed --> [*]: DELETE
```

## Pendiente

- Cruces que quedan de la fase 0: `media` escribe las columnas de procesado de `videos` (B-101),
  `interactions` su `favorite_count` (B-098), «Mis favoritos» cruza tablas (B-099) y `videos`
  lee el nombre del dueño de `users` (B-104).
- ACL de V2 (B-068, decisión 27) y enlaces temporales (decisión 28).
