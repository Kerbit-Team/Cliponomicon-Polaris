# interactions — notas

Favoritos (`video_favorites`), reacciones (`video_reactions`), vistos (`video_views`) y comentarios (`video_comments`)
sobre un clip. Rutas
`/interactions/*` y, sin prefijo, las de enlaces y vistos; casos de uso `FavoriteVideo`, `ReactToVideo`, `TrackViews` y
`Comments`. Pantalla «Comentarios» en `entrypoints/backoffice.py`.

## Lo que ya está decidido

- **Favorito o reacción exigen estar autenticado y que la ACL permita «interactuar»**, que a su vez
  exige «ver» ([access](../access/AGENTS.md)). Ver las reacciones de un clip pide solo «ver».
- **Por un enlace temporal** (B-069): `/links/{code}/favorite` y `/links/{code}/reactions`, en `unprefixed_router` (fuera
  del prefijo `/interactions`). Usan `FavoriteVideo` y `ReactToVideo` con el `LinkGrant` del enlace en vez de la ACL.
  El favorito queda guardado igual, y «Mis favoritos» lo enseña solo si la ACL deja ver el clip.
- **«Mis favoritos» oculta, en la consulta, los clips que el usuario ya no puede ver**, con el mismo
  filtro SQL que `/videos`. El favorito no se borra: vuelve si la regla cambia. Ese filtro se
  importa de `videos.infrastructure.access_filter` con una excepción B-086 marcada con B-099.
- **Varias reacciones por usuario y clip, hasta un máximo de tipos distintos**: ajuste
  `InteractionsSettings.max_reactions_per_user` (2 por defecto), el piloto de la configuración
  persistida.
- **Vistos (B-070, decisión 33): una fila por usuario y clip** en `video_views`. Las rutas son las de la decisión
  (`/videos/{id}/views`, `/videos/{id}/seen`, `/videos/seen`, `/links/{code}/views`), en `unprefixed_router`.
  - Lo avisa el frontend al empezar la reproducción; `/stream` no cuenta, porque llega sin sesión y en trozos.
  - `TrackViews` comprueba primero que el clip existe y se puede ver (ACL o `LinkGrant`) y solo después ignora a un
    anónimo: un enlace malo responde igual con o sin sesión. Desmarcar solo pide que el clip exista.
  - Escribe con un upsert (`ON DUPLICATE KEY UPDATE` en MySQL, `ON CONFLICT` en SQLite): dos reproducciones a la vez
    cuentan las dos. En MySQL las asignaciones se aplican en orden, así que `seen_at` va antes que `seen`.
  - Marcar a mano no suma visualización ni cambia `seen_at` si ya estaba visto; desmarcar deja la fila con sus fechas.
  - No importa `videos`: recibe un `ClipLookup` que monta `wiring.py`. El filtro `?seen=` de `/videos` une
    `video_views` desde el repositorio de `videos`, con una excepción B-099 (acordado 2026-11-29).
- **Comentarios (B-071, decisión 34): lineales**, con `parent_id` preparado y sin usar.
  - Leer pide «ver»; comentar y editar, «interactuar» (ACL o `LinkGrant`). Editar, solo el autor. Borrar: el autor
    sin mirar la ACL, el dueño del clip o un admin (acordado 2026-11-29).
  - El borrado es lógico (`deleted_at`, `deleted_by`): el comentario sigue en la lista sin texto. Un admin que borra
    uno ajeno en un clip ajeno queda en la auditoría.
  - El autor llega por `AuthorNames`, que `wiring.py` responde con una consulta a `users` por página.
  - `comment_count` no se guarda: lo calcula la consulta del listado de `videos` (subconsulta, excepción B-099) y la
    de «Mis favoritos».

## Fusión de cuentas (B-082)

- Orden `jobs.interactions.user.merge` (`MergeInteractionsOfUser`), con el puerto `InteractionMergeStore`. Las reglas
  están en `domain/merge.py`:
  - favorito del mismo clip en las dos cuentas: uno, con la fecha más antigua;
  - visto (`merge_views`): visto si cualquiera lo estaba, con la fecha de visto más antigua; las reproducciones se suman;
    el origen y el dispositivo, del visto más reciente; la primera fecha, la menor, y la última, la mayor;
  - reacciones (`merge_reactions`): unión sin repetir emoji y, por encima de «Reacciones por usuario», las más recientes;
  - comentarios: autor y `deleted_by`.
- Borra primero las filas de la cuenta eliminada y luego reescribe las de la que se queda en esos clips. Mantiene
  `videos.favorite_count` como `add_favorite` (B-098). Repetida, no cambia nada. Plan [2026-11-30-fusion-cuentas.md](../../../docs/plans/archive/2026-11-30-fusion-cuentas.md).

## Pendiente

- Escribe el `favorite_count` de `videos` (B-098) y «Mis favoritos» cruza tablas con `videos`
  (B-099).
