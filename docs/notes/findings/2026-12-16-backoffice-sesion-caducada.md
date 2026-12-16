# Con la sesión caducada, el backoffice enseña un error en vez del login

**Tipo:** bug
**Dónde:** middleware `backoffice_identity` de `app/bootstrap/backoffice/mount.py`, con el cliente Primer
**Encontrado:** 2026-12-16, en la rama `chore/mateu-3.0.25`. Comprobado en Chromium con Mateu 3.0.11 y 3.0.25, borrando la cookie

Si la cookie falta o ya no vale y el navegador conserva la marca de Mateu (`__mateu_auth_session` en `localStorage`), la
pantalla pide sus datos, Mateu responde 403 y sale «You don't have access. Sign in again, or ask for access to this
screen», en inglés y solo con el botón «Try again». No hay menú ni enlace al login.

**Rodeo:** abrir `/backoffice/login`.

**Propuesta:** responder 401 en `/backoffice/mateu/v3/sync` cuando no hay ninguna sesión válida, y dejar el 403 para quien sí la
tiene pero no puede ver la pantalla. El código del cliente vuelve a pedir el login con un 401; falta probarlo.

**Arreglarlo cuesta:** un cambio pequeño en el middleware, sus tests (hoy esperan 403 sin sesión) y una prueba en el navegador.
