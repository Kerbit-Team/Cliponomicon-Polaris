# steam — notas

Juegos de Steam (caché `steam_games`) y clientes de Steam Web API y SteamGridDB
(`app/shared/infrastructure/providers/steam/`). Lo usa `catalog` para importar categorías, a
través de `steam/wiring.py`. Clave y URL en la sección de ajustes «Steam y SteamGridDB».

## Diagrama: integraciones con Steam y SteamGridDB

```mermaid
sequenceDiagram
    autonumber
    participant C as Cliente
    participant SR as GET /steam/users/id/games
    participant SC as SteamClient
    participant ST as Steam Web API
    participant SSG as StoreSteamGame
    participant DB as MySQL
    participant CR as POST /category/steam/import
    participant SG as SteamGridDB

    C->>SR: steam_id, vanity o URL
    SR->>SC: get_owned_games
    SC->>ST: ResolveVanityURL (si hace falta)
    SC->>ST: GetOwnedGames
    SR->>SSG: upsert por appid de cada juego válido
    SSG->>DB: steam_games + commit
    SR-->>C: juegos con URLs de imagen del CDN de Steam

    C->>CR: admin {steam_appid o steamgriddb_game_id, URLs opcionales}
    CR->>SG: games/steam/appid o games/id
    CR->>SG: grids 600x900 y 920x430 (si no se dieron URLs)
    CR->>DB: upsert_steam_category (guarda solo URLs) + commit
    CR-->>C: 201 categoría
```
