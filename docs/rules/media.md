# Vídeo, worker y procesado

Se lee antes de tocar el módulo `app/modules/media/`, el worker (`app worker`),
FFmpeg/ffprobe, el almacenamiento o la entrega de ficheros (`/stream`, `/clip`, `/download`,
`/thumbnail`). Sale de la antigua persona `media-worker`. El flujo completo está en
[media/AGENTS.md](../../app/modules/media/AGENTS.md) y el catálogo de órdenes y trabajos en
[events.md](../notes/events.md).

## Lo que se mira primero

`app/modules/media/` (`ProcessVideo`, `LocalVideoStorage`, `FfmpegVideoTranscoder`, avisos a
Discord), el flujo `app/modules/orchestration/flows/clip_processing.py`,
`tests/videos/test_video_transcoder.py`, `tests/media/` y `tests/db/test_clip_processing_flow.py`.

## El ciclo de vida

- **Solo transiciones válidas**: `pending → processing → ready | failed`. Un vídeo que no está
  `ready` no se presenta como reproducible.
- **Un trabajo puede ejecutarse dos veces** (reintento, reinicio del worker, entrega repetida del
  bus): todo paso es idempotente. Se piensa siempre qué pasa si llega dos veces o tras un corte.
- **Las salidas se escriben en `processing_tmp/` y se mueven al final**: nunca queda un fichero
  parcial visible. Si FFmpeg falla a mitad, se limpian los temporales.
- **Cada fallo queda registrado** en `worker_events` y `video_processing_errors`, con `error_type`
  y un mensaje útil para el backoffice.

## Límites y coste

- **Tiempos (`job_timeout`), tamaño, duración y formatos** son ajustes de `media`
  ([code.md](code.md) › Configuración). **Sus valores por defecto no se cambian sin confirmarlo
  con el usuario.**
- Se considera el coste de CPU de cada preset antes de añadirlo o cambiarlo.

## Despliegue

- **API y worker comparten el mismo volumen de vídeos y la misma configuración**
  ([environment.md](environment.md)).
- **El worker no recarga en dev**: tras cambiar código de procesado, reinicia el contenedor
  `worker`.

## Tests

- **Los comandos FFmpeg se cubren con el transcoder simulado**; FFmpeg real solo en
  `integration`.
- **El ciclo entero** (`pending → processing → ready | failed`) y la entrega (`/stream`,
  `/thumbnail`, `/download`) se prueban cuando cambia el procesado.
- Un cambio en el procesado se verifica además a mano, con un vídeo real en el stack de
  desarrollo, y el informe dice cuál.

## Coordinación

- **El contrato HTTP de vídeos lo consume el frontend**: cambiarlo sigue
  [code.md](code.md) y se refleja en [api.md](../notes/api.md).
