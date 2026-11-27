# `.env.example` y el README documentan dos variables que nadie lee

**Tipo:** código muerto
**Dónde:** `.env.example` (`APP_HOST`, `API_NETWORK_ALIAS`) y la tabla «Variables principales» del `README.md` (`APP_HOST`)
**Encontrado:** 2026-11-27, en la rama `chore/remove-prod-compose`

Ni `app/`, ni `config/`, ni el compose de desarrollo leen `APP_HOST` ni `API_NETWORK_ALIAS`. Quien
rellena su `.env` las configura sin efecto.

**Arreglarlo cuesta:** quitar las dos líneas de `.env.example` y una fila del `README.md`. Antes,
preguntar a devops si su compose usa `API_NETWORK_ALIAS`.
