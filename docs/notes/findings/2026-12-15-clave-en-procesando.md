# Una `Idempotency-Key` se queda en «procesando» si la API se apaga a mitad de una subida

**Tipo:** bug
**Dónde:** `POST /videos` con `Idempotency-Key` (`app/modules/videos/entrypoints/routes.py`, `_get_or_start_idempotency_record`)
**Encontrado:** 2026-12-15, en la rama `refactor/idempotencia-sesion-propia`, leyendo el código

La clave se guarda como `processing` antes de subir y pasa a `completed` o `failed` al acabar. Si el proceso muere en medio, nadie
la cambia, y repetir la petición con esa clave responde siempre 409 «Idempotent request is still processing». Pasa lo mismo si el
fallo llega después de guardar el clip, al montar la respuesta: el clip existe y la clave no lo dice. Los registros tampoco se
borran nunca.

**Rodeo:** repetir la subida con otra clave.

**Arreglarlo cuesta:** decidir cuánto tiempo se espera antes de dar por muerta una clave en `processing`, y si se purgan las antiguas.
