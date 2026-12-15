# Límites entre `videos` e `interactions`

**Estado:** HECHO 2026-12-15, archivado
**Backlog:** B-086 (primera parte), B-098, B-099, B-100 y B-105 (parte de `interactions`) · **Requisitos:** — · **Conduce:** SrSpooderman

| Fase | Se ocupa de | Necesita | Estado |
|---|---|---|---|
| A | `videos` deja de usar por dentro `interactions` y pide los datos de toda la página de una vez | — | `HECHA (2026-12-15)` |
| B | `interactions` deja de usar por dentro `videos`: «Mis favoritos», contador, permisos y títulos | A | `HECHA (2026-12-15)` |

## El encargo

«vamos con la B-086» (2026-12-15).

*Respondido al escribir el plan* (2026-12-15):

- **¿Qué cubre el plan?** Solo los cruces entre `videos` e `interactions`: 17 de las 42 excepciones. `videos` ↔ `media`
  (18) y las 7 sueltas tendrán su plan.
- **¿Cómo se separan las consultas que mezclan tablas de los dos módulos?** Pasando ids: `interactions` da los de los
  clips favoritos o vistos de la persona, y `videos` filtra y pagina con ellos.
- **¿Cómo se actualiza `favorite_count`?** En el momento: `interactions` le pide a `videos`, por su `public.py`, que sume
  o reste uno, en la misma transacción que el favorito. Cambia lo que proponía B-098 (un evento).
- **¿Dónde vive `GET /interactions/me/video-favorites`?** Su código pasa a `videos`, que ya sabe montar la ficha, filtrar
  por permisos y paginar. La dirección y la respuesta no cambian.
- **¿Se arregla B-105 aquí?** Sí, en `interactions`: ante un favorito o una reacción repetidos se deshace solo esa
  escritura. B-105 queda abierto para `accounts`.
- **¿Cómo se entrega?** El plan y la fase A en la misma rama y MR; la fase B, en la suya. Cambiado al terminar la A: «no
  hace falta mr vamos a hacer esta rama todo el proceso en fases». Las dos fases van en una rama y una MR.

## Contra qué corre

- El contrato HTTP no cambia: mismas rutas, mismos campos y mismos nombres de esquema en el OpenAPI.
- Decisiones «Ya decididas» (1), (2) y (4) de [decisions.md](../../notes/decisions.md): desde fuera solo se usa `public.py`,
  no hay SQL entre tablas de módulos distintos, e `interactions` depende de `videos`, no al revés.
- El filtro de la ACL se aplica en la consulta, así que la página y el total salen bien (B-068).
- Las excepciones de `.importlinter` solo pueden reducirse.

## Lo que se encontró

- **N+1 (B-100).** `GET /videos` sin sesión hace 15 consultas con 1 clip, 23 con 2 y 31 con 3: 8 más por clip. Con 20
  clips serían unas 167. Casi todo viene de `ReactToVideo.get_counts`, que vuelve a cargar el clip entero y a
  preguntar a la ACL para contar sus reacciones. «Mis favoritos» y el carrusel hacen lo mismo.
- **Pasar ids es viable.** Página y total sobre una tabla temporal de 20.000 filas y dos columnas, en el MySQL de
  desarrollo (orientativo, la tabla real tiene más columnas):

  | Ids | `IN` | `NOT IN` |
  |---|---|---|
  | 1.000 | 9 ms | 19 ms |
  | 5.000 | 43 ms | 33 ms |
  | 10.000 | 85 ms | 57 ms |

- **Cruces que el linter cuenta como uno solo**, porque mira imports y no consultas: además de «Mis favoritos» y el
  contador, `interactions` usa la tabla `videos` en `visible_clip_ids` («marcar todo como visto»), en
  `all_with_titles` (pantalla «Comentarios») y en la fusión de cuentas.
- **El contador pierde sumas.** `add_favorite` lee `favorite_count`, suma y escribe: dos favoritos de personas
  distintas a la vez pueden contar uno. La fase B lo hace con un `UPDATE` que suma en la base.

## Fase A: `videos` pide lo de `interactions` por un puerto

`videos` declara en `domain/ports.py` lo que necesita (`InteractionsOfClips`) y `wiring.py` lo monta sobre los
repositorios de `interactions`, como ya hace con `CatalogReferences` y `catalog`.

- [x] `interactions`: favoritos entre varios clips, reacciones de varios clips e ids vistos por una persona, en una
      consulta cada uno.
- [x] `videos`: puerto, adaptador y rutas (`/videos`, `/videos/{id}`, `PATCH`, `/carousel`, `/links/{code}`) con una sola
      lectura por respuesta. El permiso ya lo comprueba el caso de uso que carga los clips.
- [x] `?seen=` con los ids vistos, y `comment_count` fuera de la entidad `Video` y de su consulta.
- [x] «Mis favoritos» usa las mismas lecturas por lote, todavía en `interactions`.
- [x] Las 6 excepciones de `videos` a `interactions`, fuera de `.importlinter`.
- [x] Tests: lecturas por lote (`db`), filtro `seen` (`db`; el HTTP ya existía) y que las consultas no crecen con los clips (`db`).

## Fase B: `interactions` usa solo el `public.py` de `videos`

- [x] Favoritos y reacciones reciben `Clips`, de `videos.public`, que sustituye al `ClipLookup` de vistos y comentarios.
- [x] `videos.public` ofrece sumar y restar favoritos, con un `UPDATE` atómico; lo usan los favoritos y la fusión de
      cuentas (B-098).
- [x] «Mis favoritos» pasa a `videos`, con los ids de los favoritos en orden (B-099).
- [x] Clips visibles y títulos se piden a `videos`.
- [x] Un favorito o una reacción repetidos deshacen solo su escritura (B-105).
- [x] Las 11 excepciones de `interactions` a `videos`, fuera de `.importlinter`.
- [x] Tests de cada punto, con los dos favoritos a la vez y la ACL en «Mis favoritos».

## Cómo se verá

Nada nuevo que ver: las respuestas son las mismas. Se comprueba con los tests HTTP que ya existen, con el OpenAPI
antes y después, y contando las consultas de `GET /videos` en el stack de desarrollo.

## Preguntas abiertas

Ninguna.

## Fuera de este plan

- `videos` ↔ `media` (B-101), el dueño del clip (B-104), `catalog` y `steam`: los otros 25 casos de B-086.
- Las consultas que ya hace la propia carga de un clip (categorías, tags, variantes, errores y dueño).
- B-105 en `accounts`.

## Cómo quedó

**Fase A** (2026-12-15):

- `GET /videos` sin sesión hace 9 consultas en el MySQL de desarrollo, tenga 1, 2 o 3 clips (antes 15, 23 y 31).
- El OpenAPI es idéntico al de antes. Para eso, `VideoReactionCountResponse` vive en `interactions/public.py` y la usan
  los dos módulos: dos clases con el mismo nombre habrían cambiado los nombres de los esquemas.
- El adaptador se monta en `videos/wiring.py` con los repositorios y no con las dependencias de `interactions/wiring.py`,
  que ya importa el de `videos`: se importarían en círculo.
- Las excepciones pasan de 42 a 36.

**Fase B** (2026-12-15):

- `videos.public` ofrece `Clips`: datos para la ACL, ids visibles, títulos, bloqueo y `favorite_count`.
- Apareció algo que el plan no preveía: con el `UPDATE` atómico solo, 10 personas marcando a la vez el mismo clip en el
  MySQL de desarrollo daban 6 errores de interbloqueo. Bloqueando el clip antes de escribir, 10 favoritos, contador en 10
  y ningún error, en tres rondas.
- Los favoritos a la vez se probaron a mano en MySQL, con datos temporales ya borrados: los tests usan SQLite, que no
  bloquea por fila. Allí se comprueba que la suma se hace en la base y que un repetido no deshace lo demás.
- El OpenAPI sigue idéntico. Las excepciones pasan de 36 a 25.

## Al terminar

La MR de la última fase pasa las conclusiones a las notas, mueve este fichero a `docs/plans/archive/` y deja el estado en
`HECHO`.
