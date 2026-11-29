# interactions — notas

Favoritos (`video_favorites`), reacciones (`video_reactions`) y vistos (`video_views`) sobre un clip. Rutas
`/interactions/*` y, sin prefijo, las de enlaces y vistos; casos de uso `FavoriteVideo`, `ReactToVideo` y `TrackViews`.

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

## Pendiente

- Escribe el `favorite_count` de `videos` (B-098) y «Mis favoritos» cruza tablas con `videos`
  (B-099).
