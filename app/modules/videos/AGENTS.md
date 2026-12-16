# videos — notas

El clip: metadata, propietario, subida y borrado. Conserva las tablas de asignación
clip↔categoría y clip↔tag. Emite `videos.clip.created`, `videos.clip.updated` (al editar, B-073) y
`videos.clip.deleted` ([events.md](../../../docs/notes/events.md)). Los ficheros y el procesado son de
[media](../media/AGENTS.md).

- **`GET /carousel` vive aquí** (B-078): pinta los clips como en `/videos`, pero los elige
  [discovery](../discovery/AGENTS.md), montado en `wiring.py` (`get_daily_carousel`). Cada clip pasa además por
  `GetVideo`, así que una regla que oculta un clip a ese usuario lo quita también del carrusel.
- `ready_clips` y `existing_ids` del repositorio dan los clips `ready` con sus categorías y qué ids siguen existiendo,
  sin cargar el clip entero, para `clippers` y `discovery`.

## Visibilidad y permisos

- **Ver, descargar, interactuar e incrustar los decide la ACL** ([access](../access/AGENTS.md),
  decisión 27). `GetVideo` pregunta `can()` por la acción que se pide (ver, por defecto).
  `ListVideos` pide a `access` el `ViewFilter` de quien mira y lo pasa en `VideoListFilters.access`.
  El repositorio lo aplica en su SQL (`infrastructure/access_filter.py`), así que la página y el
  total ya salen filtrados. Ese SQL tiene que dar lo mismo que `ViewFilter.admits`:
  `tests/db/test_video_access_listing.py` lo compara con reglas al azar.
- `clip_facts(video)` (en `public.py`) da a la ACL lo que necesita del clip: id, dueño, categorías y tags.
- Las reglas de un clip (`ClipAccessRules`) y sus enlaces temporales (`ClipLinks`, rutas en
  `entrypoints/link_routes.py`, B-069) cargan el clip y pasan su `ClipFacts` a `access`, que decide quién puede.
- `seen` y `seen_at` (B-070) salen en el listado, el detalle y el enlace, solo con sesión. `ListVideos` resuelve el
  filtro `?seen=` pidiendo los ids vistos y pasándolos en `VideoListFilters` (`only_ids`, `except_ids`).
- **Lo de `interactions` llega por el puerto `InteractionsOfClips`** (favorito, reacciones, comentarios y visto), que
  monta `wiring.py`: `interactions` depende de `videos` y no al revés. Las rutas lo leen una vez por respuesta
  (`ClipDetails`), no por clip (B-100). No mira la ACL: recibe clips que el caso de uso ya ha dejado ver.
- **Lo de `media` llega igual**: variantes y último error salen de `FilesOfClips` (`media.public`), una vez por respuesta, y
  no están en la entidad `Video`. La subida guarda el original por el puerto `OriginalFiles`.
- **`GET /interactions/me/video-favorites` vive aquí** (`ListFavorites`, B-099): `interactions` da los ids en orden y
  `videos` aplica la ACL, pagina y carga los clips. Un clip que la persona ya no puede ver no sale ni cuenta en el total.
- **Lo que otros módulos piden de un clip está en `Clips`** (`public.py`): sus datos para la ACL, cuáles se pueden ver,
  títulos, bloqueo y `favorite_count`. No hace `commit`: guarda quien lo llama, en su transacción (B-098).
- **El clip guarda solo los ids de su dueño, sus categorías y sus tags** (B-086, B-104). Sus nombres son de `accounts` y
  `catalog`, y los lee `ReadClipLabels` (`entrypoints/clip_labels.py`) una vez por respuesta. Las claves foráneas siguen,
  por nombre de tabla: quien use los modelos importa antes `app.bootstrap.models`.
- **El estado de procesado y la miniatura los cambia `media` con `ClipProcessing`** (`public.py`), también sin `commit`
  (B-101). Son columnas de `videos`; qué guarda cada uno está en [media](../media/AGENTS.md).
- Editar metadata: propietario, admin o super_admin. Borrar: propietario o super_admin
  (`videos/domain/video.py`; no son de la ACL).

## Flujo de subida (`POST /videos`)

1. Normaliza título/descr./tags y calcula hash de la petición (metadata + contenido del fichero).
2. Si llega `Idempotency-Key`: busca/crea registro (`scope=videos.upload`, usuario, key).
   Repetición completada → devuelve la respuesta guardada; payload distinto o en curso → 409.
   Una clave en curso desde hace 15 minutos es de una subida que murió: la repetición la toma y sube de nuevo.
   Guardado el clip, la clave pasa a `saved` con su id, y una repetición responde con ese clip. Queda un hueco: si el
   proceso muere entre el `commit` del clip y esa marca, la repetición crea otro.
3. `UploadVideo`: genera UUID, `LocalVideoStorage.save_original` valida MIME, tamaño (en streaming por
   chunks de 1 MiB) y duración (ffprobe), y guarda en `originals/<id>/original.<ext>`.
4. Crea la fila `videos` con `processing_status=pending` y, en el mismo `commit`, sus reglas
   (`access_rules`, `ManageRules.stage`) y `videos.clip.created` en el outbox. Un clip restringido
   nunca es público, ni por un momento. Si algo falla, `rollback` y borra el original.
5. Responde 201 sin esperar al procesado: el evento arranca el flujo `media.clip.processing` (1.8a).
   Ya no hay 503 por la cola.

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
    participant OB as Outbox

    C->>R: multipart (file, metadata) + Idempotency-Key opcional
    R->>R: normaliza los campos y calcula el hash (metadata + contenido)
    opt hay Idempotency-Key
        R->>IR: get o start(scope videos.upload, user, key)
        alt completada con el mismo hash
            R-->>C: respuesta guardada (replay)
        else guardada sin respuesta (saved)
            R-->>C: 201 con el clip ya guardado
        else hash distinto, o en curso desde hace menos de 15 min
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
    UV->>OB: videos.clip.created (arranca el flujo de procesado)
    UV->>UV: UnitOfWork.commit() (si falla: rollback y borra el original)
    R->>IR: mark_saved(id del clip)
    R->>IR: complete(201, body)
    R-->>C: 201 VideoDetail (pending)
```

## Diagrama: estados de un vídeo

```mermaid
stateDiagram-v2
    [*] --> pending: POST /videos
    pending --> processing: el rol worker ejecuta jobs.media.clip.process
    processing --> ready: transcode correcto
    processing --> pending: fallo temporal con reintentos por delante
    processing --> failed: original ausente o ilegible, o último intento
    failed --> pending: «Reprocesar» de super_admin (borra las salidas)
    pending --> pending: app media resume-processing (clip sin flujo en marcha)
    ready --> [*]: DELETE
    failed --> [*]: DELETE
```

## Fusión de cuentas (B-082)

- Orden `jobs.videos.clips.reassign`, primer paso del flujo `accounts.users.merge`: `ReassignClipsOfUser` pasa los clips de
  la cuenta eliminada a la que se queda (`VideoRepository.reassign_owner`). Repetida, no mueve nada más. Plan [2026-11-30-fusion-cuentas.md](../../../docs/plans/archive/2026-11-30-fusion-cuentas.md).

## Pendiente

- ACL de V2 (B-068, decisión 27) y enlaces temporales (decisión 28).
