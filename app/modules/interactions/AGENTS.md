# interactions — notas

Favoritos (`video_favorites`) y reacciones (`video_reactions`) sobre un clip. Rutas
`/interactions/*`; casos de uso `FavoriteVideo` y `ReactToVideo`.

## Lo que ya está decidido

- **Favorito o reacción exigen estar autenticado y que la ACL permita «interactuar»**, que a su vez
  exige «ver» ([access](../access/AGENTS.md)). Ver las reacciones de un clip pide solo «ver».
- **Por un enlace temporal** (B-069): `/links/{code}/favorite` y `/links/{code}/reactions`, en `links_router` (fuera
  del prefijo `/interactions`). Usan `FavoriteVideo` y `ReactToVideo` con el `LinkGrant` del enlace en vez de la ACL.
  El favorito queda guardado igual, y «Mis favoritos» lo enseña solo si la ACL deja ver el clip.
- **«Mis favoritos» oculta, en la consulta, los clips que el usuario ya no puede ver**, con el mismo
  filtro SQL que `/videos`. El favorito no se borra: vuelve si la regla cambia. Ese filtro se
  importa de `videos.infrastructure.access_filter` con una excepción B-086 marcada con B-099.
- **Varias reacciones por usuario y clip, hasta un máximo de tipos distintos**: ajuste
  `InteractionsSettings.max_reactions_per_user` (2 por defecto), el piloto de la configuración
  persistida.

## Pendiente

- Escribe el `favorite_count` de `videos` (B-098) y «Mis favoritos» cruza tablas con `videos`
  (B-099).
