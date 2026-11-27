# interactions — notas

Favoritos (`video_favorites`) y reacciones (`video_reactions`) sobre un clip. Rutas
`/interactions/*`; casos de uso `FavoriteVideo` y `ReactToVideo`.

## Lo que ya está decidido

- **Favorito o reacción exigen estar autenticado y poder ver el clip**
  ([videos](../videos/AGENTS.md) › Visibilidad).
- **Varias reacciones por usuario y clip, hasta un máximo de tipos distintos**: ajuste
  `InteractionsSettings.max_reactions_per_user` (2 por defecto), el piloto de la configuración
  persistida.

## Pendiente

- Escribe el `favorite_count` de `videos` (B-098) y «Mis favoritos» cruza tablas con `videos`
  (B-099).
