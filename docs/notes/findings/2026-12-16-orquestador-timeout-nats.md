# Una espera sin mensajes de NATS se registra a veces como error del orquestador

**Tipo:** bug
**Dónde:** `fetch` de `app/shared/infrastructure/messaging/jetstream.py`
**Encontrado:** 2026-12-16, en la rama `chore/mateu-3.0.25`, en el log del worker de una instancia de prueba

Alguna vez (una en varios minutos) sale «An orchestrator round failed; trying again» con un `TimeoutError` que viene de
`subscription.fetch`. `fetch` solo captura `nats.errors.TimeoutError`, y la traza enseña un `TimeoutError` normal de Python. La
vuelta siguiente funciona y los flujos de la prueba terminaron, así que lo visible es el error en el log y la espera
hasta reintentar. Aparece con la versión anterior de Mateu y con la nueva. No se ha comprobado qué parte de `nats-py` lo lanza.

**Arreglarlo cuesta:** reproducirlo con un test y, si es solo una espera sin mensajes, tratarlo como tal en `fetch`.
