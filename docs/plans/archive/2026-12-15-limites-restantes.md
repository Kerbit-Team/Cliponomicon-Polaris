# Las últimas siete excepciones de los límites

**Estado:** HECHO 2026-12-15, archivado
**Backlog:** B-086 (última parte) y B-104 · **Requisitos:** — · **Conduce:** SrSpooderman

| Fase | Se ocupa de | Necesita | Estado |
|---|---|---|---|
| A | `catalog` → `steam` y el servicio de tokens de `accounts` | — | `HECHA (2026-12-15)` |
| B | `videos` deja de usar por dentro `catalog`: categorías y tags del clip | — | `HECHA (2026-12-15)` |
| C | `videos` deja de usar por dentro `accounts`: el dueño del clip | B | `HECHA (2026-12-15)` |

## El encargo

«vamos pero vamos a hacer la mr corrigiendo ya las 7 excepciones poco a poco pero con todo» (2026-12-15).

*Respondido al escribir el plan* (2026-12-15):

- **¿Cómo consigue `videos` el nombre del dueño?** Se lo pide a `accounts` en el momento, para todos los clips de la página de
  una vez. Nada de copias ni eventos.
- **¿Cómo se entrega?** Las tres fases seguidas, un commit por fase y una sola MR.

## Contra qué corre

- El contrato HTTP no cambia: mismas rutas, campos y nombres de esquema en el OpenAPI.
- Decisiones «Ya decididas» (1) y (2) de [decisions.md](../../notes/decisions.md): solo `public.py` desde fuera, y cada módulo
  con sus tablas.
- `GET /videos` no hace más consultas por tener más clips (B-100).

## Lo que se encontró

- **`videos` → `catalog` (4)**: la entidad `Video` lleva dentro las categorías y los tags enteros. La ACL, los filtros y los
  listados de `clippers` solo usan sus ids; los nombres solo los enseñan la ficha, el listado y el backoffice.
- **`videos` → `accounts` (1)**: la entidad lleva el dueño (usuario y nombre visible). Lo usan las respuestas, el
  backoffice, el panel «Estado», la tarjeta de Discord y una línea de log de `media`.
- **`catalog` → `steam` (1)**: la ruta importa una dependencia del `wiring.py` de `steam`. El `wiring.py` de `catalog` sí puede.
- **`jwt_service` (1)**: la ruta importa la clase para anotar un tipo. Ya hay un puerto, `AccessTokenService`.
- Las claves foráneas de `videos` a `users`, `video_categories` y `video_tags` van por nombre de tabla y se quedan.

## Fase A: las dos sueltas

- [x] `catalog/wiring.py` da `get_steamgriddb_client` a sus rutas.
- [x] `auth_routes.py` anota con `AccessTokenService`.
- [x] Las 2 excepciones, fuera de `.importlinter`.

## Fase B: categorías y tags

- [x] `catalog/public.py`, con las entidades, sus esquemas de respuesta y una lectura por lotes (`ReadCatalog`).
- [x] `Video` guarda `category_ids` y `tag_ids`. Las respuestas y el backoffice leen los nombres una vez por respuesta.
- [x] Las 4 excepciones, fuera de `.importlinter`.
- [x] Tests: lectura por lotes (`db`), orden y contenido de la respuesta, y número de consultas del listado con clips que
      tienen categorías y tags.

## Fase C: el dueño

- [x] `accounts.public` ofrece `UserNames`: usuario y nombre visible de varias cuentas en una consulta.
- [x] `Video` pierde `owner`. Lo leen de ahí las respuestas, el backoffice, el panel «Estado» y la tarjeta de Discord.
- [x] La última excepción, fuera: la lista queda vacía y las notas lo dicen.
- [x] Tests: lectura por lotes (`db`), y un cambio de nombre se ve en la siguiente petición.

## Cómo se verá

Nada nuevo que ver: las respuestas son las mismas. Se comprueba con los tests, con el OpenAPI antes y después, y comparando
la respuesta de `GET /videos` y su número de consultas en el stack de desarrollo, con el código viejo y el nuevo.

## Preguntas abiertas

Ninguna.

## Fuera de este plan

- Los `wiring.py` de `interactions` y `clippers`, que leen nombres de `accounts` y `catalog` con su propia consulta: un
  `wiring.py` puede importar cualquier módulo.
- El cliente de SteamGridDB, que sigue en `app/shared`.

## Cómo quedó

- `.importlinter` queda sin excepciones (eran 7), y se ha comprobado que un import prohibido de prueba lo hace fallar.
- `Video` guarda `owner_id`, `category_ids` y `tag_ids`. Los nombres los lee `ReadClipLabels` una vez por respuesta, de
  `UserNames` (`accounts.public`) y `ReadCatalog` (`catalog.public`).
- `VideoModel` ya no importa los modelos de `accounts` y `catalog`. Sus claves foráneas van por nombre, así que quien use los
  modelos tiene que cargar antes `app.bootstrap.models`; ya lo hacían la API, los workers, los comandos y Alembic.
- Cambia una cosa que no se ve en la API: los logs de procesado de `media` ya no llevan `username=` del dueño, solo su
  `owner_id`. `media` no tiene ese nombre, y pedirlo solo para un log no compensa.
- Comprobado en el stack de desarrollo: las respuestas de `GET /videos` y `GET /videos/{id}` son idénticas a las de antes, con 9
  consultas para 1, 2 y 3 clips. Con categorías y tags de prueba (deshechos al acabar), las consultas tampoco crecen.
- Apuntado como B-140: los `wiring.py` de `interactions` y `clippers` podrían usar también estas lecturas públicas.

## Al terminar

La última fase pasa las conclusiones a las notas, mueve este fichero a `docs/plans/archive/` y deja el estado en `HECHO`.
