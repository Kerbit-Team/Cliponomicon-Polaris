# `.env.example` documenta `API_NETWORK_ALIAS`, que nadie lee

**Tipo:** código muerto
**Dónde:** `.env.example` (`API_NETWORK_ALIAS`)
**Encontrado:** 2026-11-27, en la rama `chore/remove-prod-compose`

Ni `app/`, ni `config/`, ni el compose de desarrollo leen `API_NETWORK_ALIAS`. Quien rellena su `.env` la configura sin efecto.
`APP_HOST`, que estaba igual, se quitó el 2026-12-16.

**Arreglarlo cuesta:** quitar la línea. Antes, preguntar a devops si su compose la usa.
