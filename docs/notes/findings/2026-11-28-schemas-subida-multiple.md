# Schemas de una subida múltiple que ninguna ruta usa

**Tipo:** código muerto
**Dónde:** `BulkVideoUploadItemRequest` y `BulkVideoUploadResponse` en `app/modules/videos/entrypoints/schemas.py`
**Encontrado:** 2026-11-28, en la rama `feat/acl` (fase B de la ACL)

No hay ninguna ruta de subida múltiple: `POST /videos` sube un clip. Tampoco queda el ajuste
`MAX_BULK_VIDEO_UPLOADS`, aunque el README todavía lo nombra en la tabla de variables de entorno.

La ACL solo quita de esos schemas el campo `is_registered_only`, como en el resto de la API.

**Arreglarlo cuesta:** borrar los dos schemas y la fila del README, o recuperar la ruta si hace falta.
