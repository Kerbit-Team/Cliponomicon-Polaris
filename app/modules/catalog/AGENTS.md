# catalog — notas

Categorías (`video_categories`, propias o de Steam, con imágenes vertical y horizontal) y tags
(`video_tags`). Rutas `/category/*` y `/tags/*`. La asignación a un clip la guarda
[videos](../videos/AGENTS.md).

## Lo que ya está decidido

- **No tiene `application/`**: categorías y tags se resuelven en las rutas, que hacen ellas el
  `commit` (excepción conocida, ver [architecture.md](../../../docs/notes/architecture.md) › Capas).
- **La importación desde Steam** (`POST /category/steam/import`) usa SteamGridDB a través de
  `steam/wiring.py` y guarda solo URLs; el flujo está en [steam](../steam/AGENTS.md).
- Las imágenes propias de una categoría se guardan como BLOB en MySQL.
