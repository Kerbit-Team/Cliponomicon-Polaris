# El callback OIDC por GET responde 403 en JSON a un usuario inactivo

**Tipo:** bug
**Dónde:** `app/modules/accounts/entrypoints/auth_routes.py`, `oidc_callback_redirect` (`except InactiveUserError`)
**Encontrado:** 2026-11-28, en la rama `fases-v2/fase-1.9`

`GET /auth/oidc/callback` lo abre el navegador al volver del proveedor. Con un usuario inactivo responde
`403 {"detail": "Inactive user"}` en vez de redirigir al frontend con un error, como hace con
`error=oidc_login_failed`. La persona se queda en una página JSON de la API.

**Arreglarlo cuesta:** un `except` que redirija con `error=inactive_user` (o el mismo `oidc_login_failed`),
su test HTTP y la línea de `api.md`. Elegir el código de error toca el contrato con el frontend.
