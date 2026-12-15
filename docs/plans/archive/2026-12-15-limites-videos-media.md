# Límites entre `videos` y `media`

**Estado:** HECHO 2026-12-15, archivado
**Backlog:** B-086 (segunda parte) y B-101 · **Requisitos:** — · **Conduce:** SrSpooderman

| Fase | Se ocupa de | Necesita | Estado |
|---|---|---|---|
| A | `videos` deja de usar por dentro `media`: tipos, variantes, errores, subida y «Reprocesar» | — | `HECHA (2026-12-15)` |
| B | `media` deja de usar por dentro `videos`: estado de procesado, miniatura y entrega de ficheros | A | `HECHA (2026-12-15)` |

## El encargo

«adelante ya esta» (2026-12-15), tras mergear `videos` ↔ `interactions` y proponer `videos` ↔ `media` como lo siguiente.

*Respondido al escribir el plan* (2026-12-15):

- **¿Dónde viven el estado de procesado, el tamaño, la duración y la miniatura?** Se quedan en la tabla `videos`. `media`
  le pide a `videos`, por su `public.py`, que los guarde, en su misma transacción. Cambia lo que proponía B-101 (tabla
  propia de `media` y un evento).
- **¿Dónde vive `POST /videos/{id}/processing/retry`?** Su código pasa a `videos`, que monta la ficha del clip y llama a la
  acción pública de `media`. La dirección y la respuesta no cambian.
- **¿Cómo se entrega?** Una rama y una MR, con un commit por fase.

## Contra qué corre

- El contrato HTTP no cambia: mismas rutas, campos y nombres de esquema en el OpenAPI.
- Decisiones «Ya decididas» (1), (2) y (4) de [decisions.md](../../notes/decisions.md): solo `public.py` desde fuera, cada
  módulo con sus tablas, y el estado del clip es de `videos`.
- El ciclo `pending → processing → ready | failed`, con un `commit` por cambio de estado, y «gana la última petición» en la
  miniatura ([media/AGENTS.md](../../../app/modules/media/AGENTS.md)).
- Las excepciones de `.importlinter` solo pueden reducirse.

## Lo que se encontró

- **18 excepciones**: 7 de `videos` a `media` y 11 de `media` a `videos`.
- **La dirección que queda es `media` → `videos`**, como `interactions`: `media` cuelga ficheros de un clip. Los tipos que
  describen columnas de `videos` (`VideoProcessingStatus`, `VideoAspectRatio`) son por tanto de `videos`.
- **Variantes y errores tienen tabla propia de `media`**, pero `videos` los carga con relaciones de SQLAlchemy en cada
  lectura de un clip. Solo los enseñan la ficha y el backoffice.
- **`media` carga el clip entero** (categorías, tags, dueño) para cambiar una columna, porque reutiliza `get_video_model`.
- **`videos/wiring.py` importa `media/wiring.py`.** Para que `media/wiring.py` monte lo que necesita de `videos`, uno de los
  dos tiene que montarse sobre los repositorios del otro y no sobre su `wiring.py`, o se importarían en círculo.

## Fase A: `videos` pide lo de `media` por un puerto

- [x] `VideoProcessingStatus` y `VideoAspectRatio` pasan a `videos` y salen en su `public.py`.
- [x] Puerto `FilesOfClips`, en `media.public`: variantes y último error de varios clips en una consulta cada uno.
      Salen de la entidad `Video`; la ficha, el listado y el backoffice los leen una vez por respuesta.
- [x] La subida guarda y borra el original por un puerto de `videos`, montado en `wiring.py`. Los errores de subida salen
      en `media.public`.
- [x] «Reprocesar» por HTTP pasa a `videos`.
- [x] Las 7 excepciones de `videos` a `media`, fuera de `.importlinter`.
- [x] Tests: lecturas por lote (`db`), que borrar un clip borra sus variantes y errores (`db`) y la ruta de «Reprocesar».

## Fase B: `media` usa solo el `public.py` de `videos`

- [x] `videos.public` ofrece leer y cambiar el estado de procesado y la miniatura de un clip, sin `commit`. La miniatura
      conserva su `UPDATE` condicional.
- [x] `media` guarda variantes y errores en sus tablas, en la misma transacción que ese cambio de estado.
- [x] Las rutas de ficheros usan el permiso de ver de `videos.public`, también por un enlace temporal.
- [x] Las 11 excepciones de `media` a `videos`, fuera de `.importlinter`.
- [x] Tests de cada cambio de estado con las dos partes (`db`): listo, fallido, reintento y vuelta a pendiente.

## Cómo se verá

Nada nuevo que ver: las respuestas son las mismas. Se comprueba con los tests, con el OpenAPI antes y después, contando las
consultas de `GET /videos` en el stack de desarrollo y procesando allí un clip temporal: subida, miniatura y «Reprocesar».

## Preguntas abiertas

Ninguna.

## Fuera de este plan

- Las 7 excepciones sueltas: `catalog` (4), el dueño del clip (B-104), `steam` y `jwt_service`.
- Partir la tabla `videos` o cambiar qué columnas tiene. No hay migración.
- Los pendientes de [media/AGENTS.md](../../../app/modules/media/AGENTS.md).

## Cómo quedó

**Fase A** (2026-12-15):

- `FilesOfClips` y `ClipFiles` están en `media` y no en los puertos de `videos`: solo los usan las rutas y el backoffice, y
  el dominio de `videos` no puede importar `media.public`, que a su vez usa `videos.public`.
- El dominio de `media` no puede importar `videos.public` (arrastra la configuración, y con ella SQLAlchemy), así que
  `VideoProcessingResult.aspect_ratio` es el texto («16:9») y quien lo guarda comprueba que es un `VideoAspectRatio`.
- Las relaciones de SQLAlchemy entre `videos` y las tablas de `media` ya no existen. Al borrar un clip, sus variantes y
  errores los borra la base (`ON DELETE CASCADE`).
- El OpenAPI es idéntico. Las excepciones pasan de 25 a 16: las 7 de `videos` a `media` y 2 de `media` a `videos`.

**Fase B** (2026-12-15):

- `videos.public` ofrece `ClipProcessing`: leer el estado de un clip y cambiarlo, también la miniatura, con un `UPDATE` cada
  vez. `media` ya no carga el clip entero. `SqlAlchemyMediaProcessingRepository` y `get_video_model` desaparecen;
  `media` guarda lo suyo con `ProcessingRecords`.
- Un clip borrado mientras FFmpeg trabaja se nota al guardar, y no se escriben variantes ni errores.
- `media/wiring.py` monta los repositorios de `videos` y no importa su `wiring.py`.
- Las excepciones pasan de 16 a 7, las que quedaban fuera de este plan.
- Comprobado en el stack de desarrollo, con MySQL y FFmpeg reales y un clip temporal ya borrado: fallo, «Reprocesar», listo,
  orden repetida y dos cambios de miniatura en los que gana el último. `GET /videos` hace 9 consultas con 1, 2 y 3 clips.
  Se ejecutaron los casos de uso directamente: el flujo entero por NATS solo lo cubren los tests.

## Al terminar

La última fase pasa las conclusiones a las notas, mueve este fichero a `docs/plans/archive/` y deja el estado en `HECHO`.
